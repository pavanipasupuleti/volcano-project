"""Evidence-driven, bounded recovery for isolated KWOK experiments.

No injected cause or prescribed repair sequence is accepted by the planner.
"""
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from time import monotonic, sleep

from analyze_recovery_job import analyze_job
from diagnosis_workflow import diagnose
from plan_node_additions import plan_node_additions
from recovery_policy import validate_policy
from resource_accounting import pod_requests
from validate_repair import timestamp

RUN_LABEL = 'recovery.volcano-project/demo-run'


def fresh(evidence, policy):
    start = timestamp(evidence['collection_started_at'])
    end = timestamp(evidence['collection_finished_at'])
    now = datetime.now(timezone.utc)
    if not start <= end <= now or (now-start).total_seconds() > policy['limits']['observation_timeout_seconds']:
        raise ValueError('Stale or invalid observation timestamps')
    if evidence['context'] != policy['context']:
        raise ValueError('Context differs from policy')
    if evidence['job']['metadata']['namespace'] != evidence['namespace']:
        raise ValueError('Job namespace differs from observation scope')


def daemon_profile(evidence, node_name):
    pods = [p for p in evidence['pods']['items']
            if p['spec'].get('nodeName') == node_name
            and p.get('status', {}).get('phase') not in ('Succeeded', 'Failed')]
    overhead = dict(cpu_m=0, memory_bytes=0, pods=0)
    owners = []
    for pod in pods:
        refs = [o['uid'] for o in pod['metadata'].get('ownerReferences', [])
                if o.get('kind') == 'DaemonSet']
        if len(refs) != 1:
            raise ValueError('Overhead reference contains non-DaemonSet reservations')
        owners.extend(refs)
        for key, value in pod_requests(pod).items():
            overhead[key] += value
    if not owners or len(set(owners)) != len(owners):
        raise ValueError('A settled, nonempty DaemonSet overhead profile is required')
    return {'resources': overhead, 'daemon_uids': sorted(owners)}


def propose(evidence, ownership, policy):
    """Return a feasible bounded plan; execution uses only its first action."""
    validate_policy(policy)
    fresh(evidence, policy)
    diagnosis = diagnose(evidence)
    result = dict(status='refused', diagnosis=diagnosis, actions=[], reason='Unsupported or uncertain blockage')
    decision = diagnosis['scheduling_action']['decision']
    if decision == 'no_scheduling_repair':
        return dict(result, status='no_action', reason='All replicas assigned or completed')
    if diagnosis['status'] == 'feasible_under_supported_checks':
        return dict(result, status='wait', reason='Placement is feasible; allow scheduler/controller progress')
    if decision != 'planning_required':
        return result
    key = policy['experiment_label_key']
    selectors = [t['template']['spec'].get('nodeSelector', {}) for t in evidence['job']['spec']['tasks']]
    experiment = selectors[0].get(key)
    if not experiment or any(s.get(key) != experiment for s in selectors):
        raise ValueError('Workload lacks a shared experiment isolation label')
    pool = [n for n in evidence['nodes']['items'] if n['metadata'].get('labels', {}).get(key) == experiment]
    if not pool:
        raise ValueError('No observed experiment node for ownership and overhead validation')
    model = deepcopy(evidence)
    actions = []
    # Remove only observed, recorded experiment taints in the hypothetical model.
    # Require the complete resulting plan to be feasible before any real action.
    for node in pool:
        meta = node['metadata']
        if meta.get('annotations', {}).get('kwok.x-k8s.io/node') != 'fake':
            raise ValueError('Experiment contains a non-simulated node')
        ready = any(c.get('type') == 'Ready' and c.get('status') == 'True'
                    for c in node.get('status', {}).get('conditions', []))
        if not ready or node.get('spec', {}).get('unschedulable') or meta.get('deletionTimestamp'):
            return dict(result, status='wait', reason='Experiment node is unready, cordoned or deleting')
        target = next(n for n in model['nodes']['items'] if n['metadata']['uid'] == meta['uid'])
        for taint in node.get('spec', {}).get('taints', []):
            if taint == policy['required_simulation_taint']:
                continue
            if taint.get('key', '').startswith('node.kubernetes.io/'):
                return dict(result, status='wait', reason='Controller taint transition; re-observe')
            records = [r for r in ownership if r.get('node') == meta['name']
                       and r.get('uid') == meta['uid'] and r.get('taint') == taint
                       and r.get('added_by') == meta.get('labels', {}).get(RUN_LABEL)]
            if taint not in policy['removable_taints'] or len(records) != 1 or not records[0].get('added_by'):
                raise ValueError('Unowned or unsupported taint; capacity must not bypass it')
            same_key = [t for t in node['spec']['taints'] if t.get('key') == taint['key']]
            if len(same_key) != 1:
                raise ValueError('Ambiguous taint key')
            target['spec']['taints'].remove(taint)
            actions.append(dict(action='remove_owned_test_taint', node=meta['name'], node_uid=meta['uid'],
                                taint=taint, ownership_identity=records[0]['added_by'], experiment=experiment))
    predicted = analyze_job(model)
    if any(predicted[k]['status'] == 'unknown' for k in ('all_remaining', 'minimum_group')):
        return result
    if predicted['all_remaining']['status'] != 'feasible':
        # Measure existing system reservations; do not accept user-supplied zero overhead.
        profile = daemon_profile(evidence, pool[0]['metadata']['name'])
        capacity = plan_node_additions(model, policy, experiment, profile['resources'], [])
        if capacity['status'] != 'proposed':
            return dict(result, reason=capacity['reason'])
        for action in capacity['actions']:
            actions.append(dict(action, overhead_profile=profile))
        predicted = capacity['predicted_analysis']
    if not actions or any(predicted[k]['status'] != 'feasible' for k in ('all_remaining', 'minimum_group')):
        return result
    if len(actions) > policy['limits']['max_repair_actions']:
        return dict(result, reason='Plan exceeds action budget')
    return dict(result, status='proposed', actions=actions, predicted_analysis=predicted,
                reason='Supported simulation predicts feasible placement after permitted actions')


def run(observe, executor, policy, folder, *, execute=False):
    """Executor owns durable action intents and verification. No action retries."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    started = monotonic()
    deadline = started + policy['limits']['recovery_timeout_seconds']
    result = dict(status='refused', action_count=0, added_nodes=0, added_cpu_m=0,
                  added_memory_bytes=0, application_completion_verified=False)
    original = None
    sequence = 0
    def save(name, value):
        with (folder / name).open('x') as stream:
            json.dump(value, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
    try:
        while monotonic() < deadline:
            evidence = observe(deadline)
            fresh(evidence, policy)
            if original is None:
                original = deepcopy(evidence['job'])
            job = evidence['job']
            if any(job['metadata'][k] != original['metadata'][k] for k in ('uid','name','namespace')) or job['spec'] != original['spec']:
                raise ValueError('Job identity or specification changed')
            sequence += 1
            save(f'{sequence}-observation.json', evidence)
            plan = propose(evidence, executor.ownership, policy)
            save(f'{sequence}-plan.json', plan)
            if plan['status'] == 'no_action':
                result.update(status='successful_repair' if result['action_count'] else 'no_action', reason=plan['reason'])
                break
            if plan['status'] == 'refused':
                result.update(status='execution_failure' if result['action_count'] else 'refused', reason=plan['reason'])
                break
            if plan['status'] == 'wait':
                if not execute:
                    result.update(status='waiting', reason=plan['reason'])
                    break
                sleep(min(1, max(0, deadline-monotonic())))
                continue
            # Independently recollect and replan immediately before mutation.
            renewed = observe(deadline)
            fresh(renewed, policy)
            if any(renewed['job']['metadata'][k] != original['metadata'][k] for k in ('uid', 'name', 'namespace')) or renewed['job']['spec'] != original['spec']:
                raise ValueError('Job changed before execution')
            checked = propose(renewed, executor.ownership, policy)
            save(f'{sequence}-validation.json', {'evidence': renewed, 'plan': checked})
            if checked['status'] != 'proposed' or checked['actions'] != plan['actions']:
                if not execute:
                    result.update(status='refused', reason='Proposal changed during validation')
                    break
                continue
            if not execute:
                result.update(status='planned', actions=checked['actions'])
                break
            action = checked['actions'][0]
            limits = policy['limits']
            fresh(renewed, policy)
            if result['action_count'] + len(checked['actions']) > limits['max_repair_actions']:
                raise RuntimeError('Cumulative action budget exhausted')
            if action['action'] == 'add_simulated_node':
                total = {k: action['expected_workload_capacity'][k]+action['system_overhead'][k] for k in ('cpu_m','memory_bytes')}
                if (result['added_nodes']+1 > limits['max_added_nodes'] or
                    result['added_cpu_m']+total['cpu_m'] > limits['max_total_added_cpu_m'] or
                    result['added_memory_bytes']+total['memory_bytes'] > limits['max_total_added_memory_bytes']):
                    raise RuntimeError('Cumulative capacity budget exhausted')
                result['added_nodes'] += 1
                result['added_cpu_m'] += total['cpu_m']
                result['added_memory_bytes'] += total['memory_bytes']
            if monotonic() >= deadline:
                raise TimeoutError('Recovery time budget exhausted')
            result['action_count'] += 1
            save(f'{sequence}-action-intent.json', action)
            executor.apply(action, renewed, deadline)
        else:
            raise TimeoutError('Recovery time budget exhausted')
    except (Exception, KeyboardInterrupt) as error:
        result.update(status='execution_failure' if result['action_count'] else 'refused', reason=f'{type(error).__name__}: {error}')
    finally:
        result['elapsed_seconds'] = round(monotonic()-started, 3)
        save('result.json', result)
    return result
