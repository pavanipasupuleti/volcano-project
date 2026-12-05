#!/usr/bin/env python3
"""Generate separate synthetic snapshots and answers; never imports a diagnoser."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path
import random

MIB = 1024**2
POOL = 'recovery.volcano-project/experiment'
RUN = 'recovery.volcano-project/demo-run'
FAMILIES = ('cpu','memory','selector','taint','gang','mixed','healthy','unsupported')
LABELS = {'cpu':['insufficient_cpu'],'memory':['insufficient_memory'],
          'selector':['node_selector_mismatch'],'taint':['untolerated_taint'],
          'gang':['gang_min_available'],'mixed':['insufficient_cpu','untolerated_taint'],
          'healthy':['healthy'],'unsupported':[]}


def generate(folder):
    frozen = json.loads((folder/'freeze.json').read_text())
    for name, digest in frozen['source_sha256'].items():
        if hashlib.sha256(Path(name).read_bytes()).hexdigest() != digest:
            raise ValueError('Frozen source changed: '+name)
    if (folder/'snapshots').exists():
        raise ValueError('Dataset already generated; refusing overwrite')
    rng = random.Random(frozen['seed'])
    now = datetime.now(timezone.utc)
    stamp = now.isoformat()
    simulation = dict(key='kwok.x-k8s.io/node',value='fake',effect='NoSchedule')
    fault = dict(key='injected/fault',value='true',effect='NoSchedule')
    rows = []
    truths = []
    for family in FAMILIES:
        for variant in range(4):
            rid = 'v3-'+f'{rng.getrandbits(48):012x}'
            n = 2+variant%2
            total_cpu = 2000 if variant%2 == 0 else 4000
            total_mem = (2048 if variant%2 == 0 else 4096)*MIB
            occupied_cpu = (400 if variant%2 == 0 else 900)
            occupied_mem = (256 if variant%2 == 0 else 512)*MIB
            if family == 'gang':
                total_cpu, occupied_cpu = 2000, 500
            free_cpu, free_mem = total_cpu-occupied_cpu, total_mem-occupied_mem
            req_cpu = free_cpu+200 if family in ('cpu','mixed') else 1000
            req_mem = free_mem+128*MIB if family == 'memory' else 32*MIB
            replicas = n+1 if family == 'gang' else 1
            selector = {'type':'kwok',POOL:'evaluation'}
            if family == 'selector': selector['zone'] = 'far-away'
            spec = {'restartPolicy':'Never','nodeSelector':selector,'tolerations':[simulation],
                    'containers':[{'name':'worker','resources':{'requests':{'cpu':f'{req_cpu}m','memory':str(req_mem)}}}]}
            if family == 'unsupported':
                spec['affinity'] = {'nodeAffinity':{'requiredDuringSchedulingIgnoredDuringExecution':{'nodeSelectorTerms':[{'matchExpressions':[{'key':'restricted','operator':'Exists'}]}]}}}
            job = {'apiVersion':'batch.volcano.sh/v1alpha1','kind':'Job',
                   'metadata':{'name':'workload','namespace':'evaluation','uid':'job-'+rid},
                   'spec':{'schedulerName':'volcano','minAvailable':replicas,
                           'tasks':[{'name':'worker','replicas':replicas,'template':{'spec':deepcopy(spec)}}]}}
            nodes, pods, ownership = [], [], []
            for index in range(n):
                name = f'node-{index}'
                taints = [deepcopy(simulation)]
                if family in ('taint','mixed'): taints.append(deepcopy(fault))
                node = {'apiVersion':'v1','kind':'Node',
                        'metadata':{'name':name,'uid':rid+'-'+name,'resourceVersion':'1',
                                    'labels':{'type':'kwok',POOL:'evaluation',RUN:'owner-'+rid,'zone':'near'},
                                    'annotations':{'kwok.x-k8s.io/node':'fake'}},
                        'spec':{'taints':taints},
                        'status':{'allocatable':{'cpu':f'{total_cpu}m','memory':str(total_mem),'pods':'110'},
                                  'conditions':[{'type':'Ready','status':'True'}]}}
                node['status']['capacity'] = deepcopy(node['status']['allocatable'])
                nodes.append(node)
                if family in ('taint','mixed'):
                    ownership.append({'node':name,'uid':node['metadata']['uid'],'taint':deepcopy(fault),'added_by':'owner-'+rid})
                # Three variants use measured system overhead; the fourth also has a tenant reservation.
                reservations = [(occupied_cpu,occupied_mem,'DaemonSet','daemon')]
                if variant == 3:
                    reservations = [(100,50*MIB,'DaemonSet','daemon'),(occupied_cpu-100,occupied_mem-50*MIB,'Job','tenant')]
                for cpu,mem,kind,prefix in reservations:
                    pods.append({'metadata':{'name':f'{prefix}-{index}','namespace':'background',
                                             'ownerReferences':[{'kind':kind,'uid':prefix+'-uid'}]},
                                 'spec':{'nodeName':name,'containers':[{'name':prefix,'resources':{'requests':{'cpu':f'{cpu}m','memory':str(mem)}}}]},
                                 'status':{'phase':'Running'}})
            for index in range(replicas):
                pod = {'metadata':{'name':f'workload-worker-{index}','namespace':'evaluation',
                                   'ownerReferences':[{'uid':job['metadata']['uid']}],
                                   'labels':{'volcano.sh/task-spec':'worker','volcano.sh/task-index':str(index)}},
                       'spec':deepcopy(spec),'status':{'phase':'Pending'}}
                if family == 'healthy':
                    pod['spec']['nodeName']='node-0';pod['status']['phase']='Running'
                pods.append(pod)
            # Independent arithmetic contract: verify occupied capacity, not raw capacity.
            assert all(sum(int(p['spec']['containers'][0]['resources']['requests']['cpu'][:-1]) for p in pods
                           if p['metadata']['namespace']=='background' and p['spec']['nodeName']==node['metadata']['name']) == occupied_cpu for node in nodes)
            if family in ('cpu','mixed'): assert free_cpu < req_cpu <= total_cpu
            if family == 'memory': assert free_mem < req_mem <= total_mem
            if family == 'gang': assert free_cpu//req_cpu == 1 and replicas > n*(free_cpu//req_cpu)
            if family in ('healthy','taint','selector','unsupported'): assert req_cpu <= free_cpu and req_mem <= free_mem
            event = ''
            if variant < 2:
                phrases = {'cpu':f'{n} Insufficient cpu','memory':f'{n} Insufficient memory',
                           'selector':f"{n} node(s) didn't match Pod's node affinity/selector",
                           'taint':f'{n} node(s) had untolerated taint',
                           'mixed':f'{n} Insufficient cpu, {n} node(s) had untolerated taint'}
                if family in phrases: event=f'0/{n} nodes are available: '+phrases[family]
            snapshot = {'context':'kind-volcano-project','namespace':'evaluation',
                        'collection_started_at':stamp,'collection_finished_at':stamp,
                        'job':job,'nodes':{'items':nodes},'pods':{'items':pods},
                        'messages':{'podgroup_phase':'Running' if family=='healthy' else 'Pending',
                                    'pod_event_message':event,
                                    'podgroup_message':f'{replicas} minAvailable not satisfied' if family=='gang' and variant<2 else ''}}
            rows.append((rid,snapshot,ownership))
            truths.append({'run_id':rid,'family':family,'variant':variant,
                           'causes':LABELS[family],'expected_state':'healthy' if family=='healthy' else 'refused' if family=='unsupported' else 'blocked',
                           'score_causes':family!='unsupported','recovery_eligible':family not in ('healthy','unsupported'),
                           'nodes':n,'reserved_cpu_m_per_node':occupied_cpu,'reserved_memory_bytes_per_node':occupied_mem,
                           'concurrent_tenant':variant==3,'message_treatment':'provided' if variant<2 else 'withheld',
                           'oracle':'Construction constraints and independent occupied-capacity arithmetic; not diagnoser output'})
    # Robustness probes are state tests, kept out of the cause-label denominator.
    healthy = next(s for (rid,s,o),truth in zip(rows,truths) if truth['family']=='healthy')
    for kind in ('stale','api_failure','delayed_assignment','node_not_ready'):
        rid='v3-'+f'{rng.getrandbits(48):012x}'
        e=deepcopy(healthy)
        for p in e['pods']['items']:
            if p['metadata']['namespace']=='evaluation':
                p['spec'].pop('nodeName',None);p['status']['phase']='Pending'
        e['messages'] = {'pod_event_message':'','podgroup_message':'','podgroup_phase':'Pending'}
        if kind=='stale':
            old=(now-timedelta(minutes=5)).isoformat()
            e.update(collection_started_at=old,collection_finished_at=old)
        if kind=='api_failure': e['collection_error']='simulated API timeout'
        if kind=='node_not_ready':
            for node in e['nodes']['items']:node['status']['conditions'][0]['status']='False'
        rows.append((rid,e,[]))
        truths.append({'run_id':rid,'family':kind,'causes':[],
                       'expected_state':'refused' if kind in ('stale','api_failure') else 'waiting',
                       'score_causes':False,'recovery_eligible':False,'message_treatment':'withheld',
                       'oracle':'Explicit synthetic observation-failure or transient-state construction'})
    assert len(rows)==frozen['planned_cases'] and len({r[0] for r in rows})==len(rows)
    for directory in ('snapshots','ownership'): (folder/directory).mkdir()
    for rid,e,ownership in rows:
        (folder/'snapshots'/f'{rid}.json').write_text(json.dumps(e,indent=2)+'\n')
        (folder/'ownership'/f'{rid}.json').write_text(json.dumps(ownership,indent=2)+'\n')
    (folder/'truth.json').write_text(json.dumps(truths,indent=2)+'\n')
    manifest={'schema_version':1,'kind':'synthetic_snapshot_benchmark','seed':frozen['seed'],
              'generated_at':stamp,'reference_time':stamp,'cases':len(rows),'cause_scoring_cases':sum(t['score_causes'] for t in truths),
              'recovery_eligible_cases':sum(t['recovery_eligible'] for t in truths),
              'limitations':['Small controlled homogeneous pools, not a representative production sample',
                             'Messages are generated templates with a balanced provided/withheld treatment, not captured scheduler events',
                             'No live execution or recovery timing is implied by this dataset',
                             'The generator and adapters were designed by the same project; not an independent external validation'],
              'files_sha256':{str(p.relative_to(folder)):hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in sorted(folder.rglob('*.json'))}}
    (folder/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(f'Generated {len(rows)} separate cases; {manifest["cause_scoring_cases"]} cause-scored; no cluster calls.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=Path('data/v3_preliminary'))
    generate(parser.parse_args().output)
