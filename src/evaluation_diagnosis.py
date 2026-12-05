"""Frozen evaluation adapters; prediction functions never receive ground truth.

The structural label summary is restricted to the workload's experiment pool.
Gang is an additional label when the minimum group is infeasible despite every
remaining replica having at least one individually eligible node.
"""
from copy import deepcopy
from datetime import datetime

from baseline_detector import predict as message_predict
from diagnosis_workflow import diagnose
from validate_repair import timestamp

METHODS = ('message_baseline', 'structural', 'without_reservations', 'without_selectors_taints')
LABELS = {'insufficient_cpu', 'insufficient_memory', 'node_selector_mismatch', 'untolerated_taint'}
POOL_KEY = 'recovery.volcano-project/experiment'


def message_view(evidence):
    job = evidence.get('job', {})
    uid = job.get('metadata', {}).get('uid')
    pods = [p for p in evidence.get('pods', {}).get('items', [])
            if any(o.get('uid') == uid for o in p.get('metadata', {}).get('ownerReferences', []))]
    replicas = sum(t['replicas'] for t in job.get('spec', {}).get('tasks', []))
    scheduled = replicas > 0 and len(pods) == replicas and all(p.get('spec', {}).get('nodeName') for p in pods)
    messages = evidence.get('messages', {})
    return {'scheduled': str(scheduled),
            'pod_states': '|'.join(p.get('status', {}).get('phase', '') for p in pods),
            'podgroup_phase': messages.get('podgroup_phase', ''),
            'podgroup_message': messages.get('podgroup_message', ''),
            'pod_event_message': messages.get('pod_event_message', '')}


def predict(evidence, method, reference_time):
    """reference_time is the declared historical observation evaluation clock."""
    if method not in METHODS:
        raise ValueError('Unknown evaluation method')
    if method == 'message_baseline':
        label = message_predict(message_view(evidence))
        return {'state': 'healthy' if label == 'healthy' else 'unknown' if label == 'unknown' else 'blocked',
                'causes': [] if label == 'unknown' else [label]}
    try:
        if evidence.get('collection_error'):
            raise ValueError('Collection failed')
        start = timestamp(evidence['collection_started_at'])
        end = timestamp(evidence['collection_finished_at'])
        now = timestamp(reference_time)
        if not start <= end <= now or (now-start).total_seconds() > 30:
            raise ValueError('Stale observation')
        view = deepcopy(evidence)
        if method == 'without_reservations':
            uid = view['job']['metadata']['uid']
            view['pods']['items'] = [p for p in view['pods']['items']
                                    if any(o.get('uid') == uid for o in p['metadata'].get('ownerReferences', []))]
        if method == 'without_selectors_taints':
            for node in view['nodes']['items']:
                node.setdefault('spec', {})['taints'] = []
            for task in view['job']['spec']['tasks']:
                task['template']['spec'].pop('nodeSelector', None)
            for pod in view['pods']['items']:
                pod['spec'].pop('nodeSelector', None)
        diagnosis = diagnose(view)
        if diagnosis['status'].startswith('refused'):
            return {'state':'refused','causes':[]}
        if diagnosis['scheduling_action']['decision'] == 'no_scheduling_repair':
            return {'state':'healthy','causes':['healthy']}
        if diagnosis['status'] == 'feasible_under_supported_checks':
            return {'state':'waiting','causes':[]}
        if diagnosis['status'] != 'blocked_under_supported_checks':
            return {'state':'unknown','causes':[]}
        experiment = evidence['job']['spec']['tasks'][0]['template']['spec'].get('nodeSelector', {}).get(POOL_KEY)
        pool = {n['metadata']['name'] for n in evidence['nodes']['items']
                if experiment is None or n['metadata'].get('labels', {}).get(POOL_KEY) == experiment}
        blockers = [b for b in diagnosis['blockers'] if b['node'] in pool]
        if any(b['cause'] in ('node_not_ready','node_unschedulable','node_deleting') for b in blockers):
            return {'state':'waiting','causes':[]}
        causes = {b['cause'] for b in blockers if b['cause'] in LABELS}
        analysis = diagnosis['placement_analysis']
        fits = {}
        for report in diagnosis['eligibility']:
            if report['node'] in pool:
                replica = (report['task'], report['replica_index'])
                fits[replica] = fits.get(replica, False) or report['fits_supported_checks']
        if (analysis['job_min_available'] > 1 and analysis['minimum_group']['status'] == 'infeasible'
                and fits and all(fits.values())):
            causes.add('gang_min_available')
        return {'state':'blocked','causes':sorted(causes)}
    except (ValueError, KeyError, TypeError):
        return {'state':'refused','causes':[]}
