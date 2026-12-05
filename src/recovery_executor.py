"""Shared journalled creation, guarded mutation and cleanup for KWOK recovery."""
from copy import deepcopy
import json
import os
from time import monotonic, sleep

from experiment_session import current
from recovery_orchestrator import RUN_LABEL, daemon_profile
from resource_accounting import node_capacity


class RecoveryExecutor:
    def __init__(self, session, policy, experiment, folder):
        if current() is not session or session.scope.context != policy['context']:
            raise ValueError('An active matching experiment session is required')
        self.session, self.policy, self.experiment = session, policy, experiment
        self.folder = folder
        self.ownership = []
        self.labels = {RUN_LABEL: session.owner, policy['experiment_label_key']: experiment}

    def persist(self):
        self.session.save()
        path = self.folder / 'ownership.json'
        temporary = path.with_suffix('.tmp')
        with temporary.open('w') as stream:
            json.dump(self.ownership, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)

    def command(self, *args, deadline, cluster=False, body=None):
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError('API time budget exhausted')
        return self.session.command(*args, cluster_scoped=cluster, timeout=min(20, remaining),
                                    stdin=json.dumps(body) if body is not None else None)

    def get(self, resource, name, deadline):
        text = self.command('get', resource, name, '--ignore-not-found', '-o', 'json',
                            deadline=deadline, cluster=resource in ('nodes','namespaces'))
        return json.loads(text) if text.strip() else None

    def check_owned(self, obj, uid):
        if not obj or obj['metadata']['uid'] != uid or any(obj['metadata'].get('labels', {}).get(k) != v for k,v in self.labels.items()):
            raise RuntimeError('Resource identity or ownership changed')

    def create(self, resource, manifest, deadline):
        obj = deepcopy(manifest)
        name = obj['metadata']['name']
        if resource not in ('nodes','namespaces','jobs.batch.volcano.sh'):
            raise ValueError('Unsupported resource')
        if resource == 'jobs.batch.volcano.sh' and obj['metadata'].get('namespace') != self.session.scope.namespace:
            raise ValueError('Wrong workload namespace')
        if resource == 'namespaces' and name != self.session.scope.namespace:
            raise ValueError('Wrong namespace creation target')
        if resource == 'nodes' and obj['metadata'].get('annotations', {}).get('kwok.x-k8s.io/node') != 'fake':
            raise ValueError('Only simulated nodes may be created')
        if self.get(resource, name, deadline):
            raise RuntimeError('Refusing pre-existing resource')
        obj['metadata'].setdefault('labels', {}).update(self.labels)
        record = dict(resource=resource, name=name, uid=None, namespace=self.session.scope.namespace)
        self.session.records.append(record)
        self.persist()
        actual = json.loads(self.command('create', '-f', '-', '-o', 'json', deadline=deadline,
                                        cluster=resource in ('nodes','namespaces'), body=obj))
        record['uid'] = actual['metadata']['uid']
        self.persist()
        self.check_owned(actual, record['uid'])
        if resource == 'nodes':
            for taint in obj.get('spec', {}).get('taints', []):
                if taint in self.policy['removable_taints']:
                    self.ownership.append(dict(node=name, uid=record['uid'], taint=taint, added_by=self.session.owner))
            self.persist()
        return actual

    def patch(self, node, operations, deadline, status=False, version_guard=True):
        meta = node['metadata']
        self.check_owned(node, meta['uid'])
        patch = [{'op':'test','path':'/metadata/uid','value':meta['uid']}]
        # Controllers may add their own labels between GET and PATCH. Guard
        # only this experiment's ownership labels so benign controller changes
        # do not make a safe, unrelated node transition fail.
        for key, value in self.labels.items():
            escaped_key = key.replace('~', '~0').replace('/', '~1')
            patch.append({'op':'test','path':f'/metadata/labels/{escaped_key}','value':value})
        if version_guard:
            patch.append({'op':'test','path':'/metadata/resourceVersion','value':meta['resourceVersion']})
        patch += operations
        args = ['patch','node',meta['name'],'--type=json','-p',json.dumps(patch)]
        if status:
            args.append('--subresource=status')
        return self.command(*args, deadline=deadline, cluster=True)

    def initialize_node(self, candidate, deadline):
        manifest = deepcopy(candidate)
        status = manifest.pop('status')
        manifest.setdefault('spec', {})['unschedulable'] = True
        node = self.create('nodes', manifest, deadline)
        name, uid = node['metadata']['name'], node['metadata']['uid']
        while monotonic() < deadline:
            node = self.get('nodes', name, deadline)
            self.check_owned(node, uid)
            if any(c.get('type') == 'Ready' and c.get('status') == 'True' for c in node.get('status', {}).get('conditions', [])):
                break
            sleep(1)
        else:
            raise TimeoutError('Node readiness budget exhausted')
        self.patch(node, [{'op':'add','path':'/status/'+k,'value':status[k]}
                          for k in ('capacity','allocatable','addresses')], deadline, status=True)
        return self.get('nodes', name, deadline)

    def uncordon(self, node, deadline):
        # Guard the fields this setup transition depends on. Unrelated controller
        # heartbeat/resourceVersion changes must not invalidate the transition.
        # Status is verified by GET afterwards: a main-resource patch must not
        # depend on status-subresource fields being retained during patching.
        self.patch(node, [
            {'op':'test','path':'/spec/unschedulable','value':True},
            {'op':'replace','path':'/spec/unschedulable','value':False},
        ], deadline, version_guard=False)
        verified = self.get('nodes', node['metadata']['name'], deadline)
        self.check_owned(verified, node['metadata']['uid'])
        if verified['spec'].get('unschedulable') or verified['status']['allocatable'] != node['status']['allocatable']:
            raise RuntimeError('Node capacity or cordon state changed during activation')

    def apply(self, action, evidence, deadline):
        if action['action'] == 'remove_owned_test_taint':
            name = action['node']
            node = self.get('nodes', name, deadline)
            self.check_owned(node, action['node_uid'])
            record = dict(node=name, uid=action['node_uid'], taint=action['taint'], added_by=self.session.owner)
            if record not in self.ownership:
                raise ValueError('No creation provenance for taint')
            taints = node.get('spec', {}).get('taints', [])
            indices = [i for i,t in enumerate(taints) if t.get('key') == action['taint']['key']]
            if len(indices) != 1 or taints[indices[0]] != action['taint']:
                raise ValueError('Taint changed before execution')
            self.patch(node, [{'op':'test','path':'/spec/taints','value':taints},
                              {'op':'remove','path':f'/spec/taints/{indices[0]}'}], deadline)
            node = self.get('nodes', name, deadline)
            self.check_owned(node, action['node_uid'])
            if any(t.get('key') == action['taint']['key'] for t in node.get('spec', {}).get('taints', [])):
                raise RuntimeError('Taint removal verification failed')
            return
        if action['action'] != 'add_simulated_node':
            raise ValueError('Unsupported repair action')
        node = self.initialize_node(action['hypothetical_node'], deadline)
        name, uid = node['metadata']['name'], node['metadata']['uid']
        from collect_recovery_evidence import collect
        # Keep node cordoned until actual overhead matches the measured profile.
        while monotonic() < deadline:
            snapshot = collect(self.session.scope.namespace, evidence['job']['metadata']['name'], deadline=deadline)
            node = next(n for n in snapshot['nodes']['items'] if n['metadata']['name'] == name)
            self.check_owned(node, uid)
            try:
                profile = daemon_profile(snapshot, name)
            except ValueError:
                sleep(1)
                continue
            if profile != action['overhead_profile']:
                sleep(1)
                continue
            if node['status']['allocatable'] != action['hypothetical_node']['status']['allocatable']:
                raise RuntimeError('Configured capacity changed')
            available = node_capacity(snapshot)[name]['available']
            if any(available[k] < v for k,v in action['expected_workload_capacity'].items()):
                raise RuntimeError('Observed reservations exceed capacity proposal')
            self.uncordon(node, deadline)
            return
        raise TimeoutError('Could not verify recovery-node overhead within budget')

    def cleanup(self):
        # Workloads first; never remove their node if workload cleanup failed.
        order = {'jobs.batch.volcano.sh':0, 'nodes':1, 'namespaces':2}
        for record in sorted(list(self.session.records), key=lambda r: order[r['resource']]):
            deadline = monotonic()+60
            resource, name = record['resource'], record['name']
            obj = self.get(resource, name, deadline)
            if obj is not None:
                self.check_owned(obj, record['uid'] or obj['metadata']['uid'])
                record['uid'] = obj['metadata']['uid']
                self.persist()
                if resource == 'nodes':
                    pods = json.loads(self.session.command('get','pods','--field-selector',f'spec.nodeName={name}',
                                                          '-o','json', all_namespaces=True, timeout=20))['items']
                    if any(p['metadata'].get('namespace') != self.session.scope.namespace and
                           not any(o.get('kind') == 'DaemonSet' for o in p['metadata'].get('ownerReferences', [])) for p in pods):
                        raise RuntimeError('Foreign workload on owned node; refusing deletion')
                uri = (f'/apis/batch.volcano.sh/v1alpha1/namespaces/{self.session.scope.namespace}/jobs/{name}'
                       if resource == 'jobs.batch.volcano.sh' else f'/api/v1/{resource}/{name}')
                self.command('delete','--raw',uri,'-f','-', deadline=deadline, cluster=resource in ('nodes','namespaces'),
                             body={'apiVersion':'v1','kind':'DeleteOptions','preconditions':{'uid':record['uid'],
                                   'resourceVersion':obj['metadata']['resourceVersion']},'propagationPolicy':'Foreground'})
                while self.get(resource, name, deadline) is not None:
                    sleep(.2)
            if resource == 'nodes':
                # Node deletion and pod garbage collection are asynchronous.
                # Do not let the next experiment see pods assigned to a missing node.
                gc_deadline = monotonic()+90
                while True:
                    remaining = gc_deadline-monotonic()
                    if remaining <= 0:
                        raise TimeoutError('System pods remain after owned-node deletion')
                    pods = json.loads(self.session.command(
                        'get', 'pods', '--field-selector', f'spec.nodeName={name}',
                        '-o', 'json', all_namespaces=True, timeout=min(20, remaining)))['items']
                    if not pods:
                        break
                    sleep(1)
            self.session.records.remove(record)
            self.persist()


def finalize(executor, result):
    """Keep cleanup failure distinct without discarding the recovery outcome."""
    result = dict(result)
    try:
        executor.cleanup()
        result['cleanup'] = 'verified'
    except (Exception, KeyboardInterrupt) as error:
        result['recovery_status'] = result['status']
        result.update(status='cleanup_failure', cleanup=f'{type(error).__name__}: {error}')
    return result
