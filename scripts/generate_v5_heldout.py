#!/usr/bin/env python3
"""Generate v5 held-out scheduling snapshots; never imports diagnosis code."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path
import random

MIB = 1024 ** 2
POOL = 'recovery.volcano-project/experiment'
RUN = 'recovery.volcano-project/demo-run'
FAMILIES = ('cpu', 'memory', 'selector', 'taint', 'gang', 'mixed', 'healthy', 'unsupported')
CAUSES = {
    'cpu': ['insufficient_cpu'], 'memory': ['insufficient_memory'],
    'selector': ['node_selector_mismatch'], 'taint': ['untolerated_taint'],
    'gang': ['gang_min_available'], 'mixed': ['insufficient_cpu', 'untolerated_taint'],
    'healthy': ['healthy'], 'unsupported': [],
}
# Eight deterministic profiles cover 2, 3, and 4-node clusters and different
# declared capacities/reservations. Odd profiles include a concurrent tenant.
PROFILES = (
    (2, 2000, 4096, 300, 256), (3, 3000, 6144, 500, 384),
    (4, 4000, 8192, 700, 512), (2, 5000, 12288, 900, 1024),
    (3, 6000, 16384, 1100, 1536), (4, 8000, 24576, 1400, 2048),
    (2, 10000, 32768, 1800, 3072), (4, 12000, 32768, 2200, 4096),
)
ROBUSTNESS = ('stale', 'api_failure', 'delayed_assignment', 'node_not_ready')


def profile_for(variant):
    return PROFILES[variant]


def snapshot_for(rid, family, variant, now, rng):
    n, base_cpu, base_mem_mib, occupied_cpu, occupied_mem_mib = profile_for(variant)
    simulation = {'key': 'kwok.x-k8s.io/node', 'value': 'fake', 'effect': 'NoSchedule'}
    fault = {'key': 'injected/fault', 'value': 'true', 'effect': 'NoSchedule'}
    nodes, pods, ownership = [], [], []
    free_cpu_each, free_mem_each = [], []
    for index in range(n):
        # Small per-node differences avoid a homogeneous-only test while keeping
        # every profile's intended blocker true on every eligible node.
        total_cpu = base_cpu + index * 250
        total_mem = (base_mem_mib + index * 256) * MIB
        used_cpu = occupied_cpu + index * 250
        used_mem = (occupied_mem_mib + index * 256) * MIB
        free_cpu_each.append(total_cpu - used_cpu)
        free_mem_each.append(total_mem - used_mem)
        taints = [deepcopy(simulation)]
        if family in ('taint', 'mixed'):
            taints.append(deepcopy(fault))
        node = {
            'apiVersion': 'v1', 'kind': 'Node',
            'metadata': {'name': f'node-{index}', 'uid': f'{rid}-node-{index}',
                         'resourceVersion': '1',
                         'labels': {'type': 'kwok', POOL: 'evaluation',
                                    RUN: 'owner-' + rid, 'zone': 'near'},
                         'annotations': {'kwok.x-k8s.io/node': 'fake'}},
            'spec': {'taints': taints},
            'status': {'capacity': {'cpu': f'{total_cpu}m', 'memory': str(total_mem), 'pods': '110'},
                       'allocatable': {'cpu': f'{total_cpu}m', 'memory': str(total_mem), 'pods': '110'},
                       'conditions': [{'type': 'Ready', 'status': 'True'}]},
        }
        if family == 'unsupported':
            pass
        nodes.append(node)
        if family in ('taint', 'mixed'):
            ownership.append({'node': node['metadata']['name'], 'uid': node['metadata']['uid'],
                              'taint': deepcopy(fault), 'added_by': 'owner-' + rid})
        # Odd profile indices split the exact occupied reservation between a
        # DaemonSet and an unrelated tenant Job; the diagnosis must count both.
        if variant % 2:
            reservations = [
                (min(100, used_cpu), min(64 * MIB, used_mem), 'DaemonSet', 'daemon'),
                (used_cpu - min(100, used_cpu), used_mem - min(64 * MIB, used_mem), 'Job', 'tenant'),
            ]
        else:
            reservations = [(used_cpu, used_mem, 'DaemonSet', 'daemon')]
        for cpu, mem, kind, prefix in reservations:
            pods.append({
                'metadata': {'name': f'{prefix}-{index}', 'namespace': 'background',
                             'ownerReferences': [{'kind': kind, 'uid': f'{prefix}-uid-{index}'}]},
                'spec': {'nodeName': node['metadata']['name'],
                         'containers': [{'name': prefix, 'resources': {'requests': {
                             'cpu': f'{cpu}m', 'memory': str(mem)}}}]},
                'status': {'phase': 'Running'},
            })

    min_cpu_free = min(free_cpu_each)
    min_mem_free = min(free_mem_each)
    request_cpu = min_cpu_free + 100 if family in ('cpu', 'mixed') else 1000
    request_mem = min_mem_free + 64 * MIB if family == 'memory' else 32 * MIB
    gang_slots = sum(min(free_cpu_each[i] // request_cpu,
                         free_mem_each[i] // request_mem) for i in range(n))
    replicas = gang_slots + 1 if family == 'gang' else 1
    selector = {'type': 'kwok', POOL: 'evaluation'}
    if family == 'selector':
        selector['zone'] = 'far-away'
    pod_spec = {
        'restartPolicy': 'Never', 'nodeSelector': selector,
        'tolerations': [simulation],
        'containers': [{'name': 'worker', 'resources': {'requests': {
            'cpu': f'{request_cpu}m', 'memory': str(request_mem)}}}],
    }
    if family == 'unsupported':
        pod_spec['affinity'] = {'nodeAffinity': {
            'requiredDuringSchedulingIgnoredDuringExecution': {'nodeSelectorTerms': [{
                'matchExpressions': [{'key': 'restricted', 'operator': 'Exists'}]
            }]}}}
    job = {
        'apiVersion': 'batch.volcano.sh/v1alpha1', 'kind': 'Job',
        'metadata': {'name': 'workload', 'namespace': 'evaluation', 'uid': 'job-' + rid},
        'spec': {'schedulerName': 'volcano', 'minAvailable': replicas,
                 'tasks': [{'name': 'worker', 'replicas': replicas,
                            'template': {'spec': deepcopy(pod_spec)}}]},
    }
    for index in range(replicas):
        pod = {'metadata': {'name': f'workload-worker-{index}', 'namespace': 'evaluation',
                            'ownerReferences': [{'uid': job['metadata']['uid']}],
                            'labels': {'volcano.sh/task-spec': 'worker',
                                       'volcano.sh/task-index': str(index)}},
               'spec': deepcopy(pod_spec), 'status': {'phase': 'Pending'}}
        if family == 'healthy':
            pod['spec']['nodeName'] = 'node-0'
            pod['status']['phase'] = 'Running'
        pods.append(pod)

    event = ''
    if variant < 4:
        phrases = {
            'cpu': f'{n} Insufficient cpu', 'memory': f'{n} Insufficient memory',
            'selector': f"{n} node(s) didn't match Pod's node affinity/selector",
            'taint': f'{n} node(s) had untolerated taint',
            'mixed': f'{n} Insufficient cpu, {n} node(s) had untolerated taint',
        }
        if family in phrases:
            event = '0/' + str(n) + ' nodes are available: ' + phrases[family]
    snapshot = {
        'context': 'kind-volcano-project', 'namespace': 'evaluation',
        'collection_started_at': now.isoformat(), 'collection_finished_at': now.isoformat(),
        'job': job, 'nodes': {'items': nodes}, 'pods': {'items': pods},
        'messages': {'podgroup_phase': 'Running' if family == 'healthy' else 'Pending',
                     'pod_event_message': event,
                     'podgroup_message': f'{replicas} minAvailable not satisfied'
                     if family == 'gang' and variant < 4 else ''},
    }
    truth = {'run_id': rid, 'family': family, 'variant': variant, 'causes': CAUSES[family],
             'expected_state': 'healthy' if family == 'healthy' else 'refused'
             if family == 'unsupported' else 'blocked',
             'score_causes': family != 'unsupported',
             'recovery_eligible': family not in ('healthy', 'unsupported'),
             'nodes': n, 'allocatable_cpu_m_per_node': base_cpu,
             'allocatable_memory_mib_per_node': base_mem_mib,
             'reserved_cpu_m_per_node': occupied_cpu,
             'reserved_memory_mib_per_node': occupied_mem_mib,
             'concurrent_tenant': variant % 2 == 1,
             'message_treatment': 'provided' if variant < 4 else 'withheld',
             'oracle': 'Independent occupied-capacity and eligibility construction checks'}
    validate_case(snapshot, truth, free_cpu_each, free_mem_each)
    return snapshot, ownership, truth


def quantity(value, suffix):
    text = str(value)
    if not text.endswith(suffix):
        raise ValueError(f'Unexpected resource quantity: {text}')
    return int(text[:-len(suffix)])


def validate_case(snapshot, truth, free_cpu, free_mem):
    """Independent generator gate: validate occupied, not raw, capacity."""
    job = snapshot['job']
    family = truth['family']
    spec = job['spec']['tasks'][0]['template']['spec']
    requests = spec['containers'][0]['resources']['requests']
    cpu = quantity(requests['cpu'], 'm')
    memory = int(requests['memory'])
    if len(snapshot['nodes']['items']) != truth['nodes']:
        raise ValueError('Node count differs from truth metadata')
    for index, node in enumerate(snapshot['nodes']['items']):
        used_cpu = used_memory = 0
        for pod in snapshot['pods']['items']:
            if pod['spec'].get('nodeName') != node['metadata']['name'] or pod['metadata']['namespace'] == 'evaluation':
                continue
            for container in pod['spec']['containers']:
                req = container.get('resources', {}).get('requests', {})
                used_cpu += quantity(req.get('cpu', '0m'), 'm')
                used_memory += int(req.get('memory', '0'))
        raw_cpu = quantity(node['status']['allocatable']['cpu'], 'm')
        raw_memory = int(node['status']['allocatable']['memory'])
        if raw_cpu - used_cpu != free_cpu[index] or raw_memory - used_memory != free_mem[index]:
            raise ValueError('Occupied-capacity arithmetic does not match constructed profile')
    if family in ('cpu', 'mixed') and not all(cpu > x for x in free_cpu):
        raise ValueError('CPU shortage is not valid after reservations')
    if family == 'memory' and not all(memory > x for x in free_mem):
        raise ValueError('Memory shortage is not valid after reservations')
    if family == 'gang':
        possible_slots = sum(min(x // cpu, y // memory) for x, y in zip(free_cpu, free_mem))
        if not all(cpu <= x and memory <= y for x, y in zip(free_cpu, free_mem)):
            raise ValueError('Every gang replica must fit individually')
        if job['spec']['minAvailable'] <= possible_slots:
            raise ValueError('Gang minimum must exceed aggregate occupied-capacity slots')
    if family in ('healthy', 'taint', 'selector', 'unsupported'):
        if not all(cpu <= x for x in free_cpu) or not all(memory <= x for x in free_mem):
            raise ValueError('Non-capacity scenario unexpectedly exceeds occupied capacity')
    if family in ('taint', 'mixed'):
        fault = [t for node in snapshot['nodes']['items'] for t in node['spec']['taints']
                 if t['key'] == 'injected/fault']
        if len(fault) != len(snapshot['nodes']['items']):
            raise ValueError('Taint case is missing a fault taint on a test node')
    if family == 'selector' and any(n['metadata']['labels'].get('zone') == 'far-away'
                                    for n in snapshot['nodes']['items']):
        raise ValueError('Selector mismatch case has a matching node')


def generate(folder):
    folder = Path(folder)
    freeze_path = folder / 'freeze.json'
    frozen = json.loads(freeze_path.read_text())
    for name, digest in frozen['source_sha256'].items():
        if hashlib.sha256(Path(name).read_bytes()).hexdigest() != digest:
            raise ValueError('Frozen source changed: ' + name)
    if (folder / 'snapshots').exists():
        raise ValueError('Dataset already generated; refusing overwrite')
    rng = random.Random(frozen['seed'])
    now = datetime.now(timezone.utc)
    stamp = now.isoformat()
    rows, truths = [], []
    for family in FAMILIES:
        for variant in range(len(PROFILES)):
            rid = 'v5-' + f'{rng.getrandbits(48):012x}'
            evidence, ownership, truth = snapshot_for(rid, family, variant, now, rng)
            rows.append((rid, evidence, ownership))
            truths.append(truth)
    # State-only probes are intentionally separate from cause-label scoring.
    reference, _, _ = snapshot_for('template', 'healthy', 0, now, rng)
    for kind in ROBUSTNESS:
        rid = 'v5-' + f'{rng.getrandbits(48):012x}'
        evidence = deepcopy(reference)
        evidence['job']['metadata']['uid'] = 'job-' + rid
        evidence['job']['metadata']['name'] = 'workload'
        for pod in evidence['pods']['items']:
            if pod['metadata']['namespace'] == 'evaluation':
                pod['metadata']['ownerReferences'][0]['uid'] = evidence['job']['metadata']['uid']
                pod['spec'].pop('nodeName', None)
                pod['status']['phase'] = 'Pending'
        evidence['messages'] = {'pod_event_message': '', 'podgroup_message': '', 'podgroup_phase': 'Pending'}
        if kind == 'stale':
            old = (now - timedelta(minutes=5)).isoformat()
            evidence['collection_started_at'] = old
            evidence['collection_finished_at'] = old
        elif kind == 'api_failure':
            evidence['collection_error'] = 'simulated API timeout'
        elif kind == 'node_not_ready':
            for node in evidence['nodes']['items']:
                node['status']['conditions'][0]['status'] = 'False'
        elif kind == 'delayed_assignment':
            evidence['observation_state'] = {'pending_age_seconds': 8, 'prior_assignment_observed': False}
        rows.append((rid, evidence, []))
        truths.append({'run_id': rid, 'family': kind, 'causes': [],
                       'expected_state': 'refused' if kind in ('stale', 'api_failure') else 'waiting',
                       'score_causes': False, 'recovery_eligible': False,
                       'message_treatment': 'withheld', 'oracle': 'Constructed robustness/state-only probe'})
    if len(rows) != frozen['planned_cases'] or len({r[0] for r in rows}) != len(rows):
        raise ValueError('Generated case count or IDs violate freeze contract')
    for directory in ('snapshots', 'ownership'):
        (folder / directory).mkdir()
    for rid, evidence, ownership in rows:
        (folder / 'snapshots' / f'{rid}.json').write_text(json.dumps(evidence, indent=2) + '\n')
        (folder / 'ownership' / f'{rid}.json').write_text(json.dumps(ownership, indent=2) + '\n')
    (folder / 'truth.json').write_text(json.dumps(truths, indent=2) + '\n')
    manifest = {
        'schema_version': 1, 'kind': 'held_out_synthetic_snapshot_benchmark', 'version': 'v5',
        'seed': frozen['seed'], 'generated_at': stamp, 'reference_time': stamp,
        'cases': len(rows), 'core_cases': len(FAMILIES) * len(PROFILES),
        'cause_scoring_cases': sum(t['score_causes'] for t in truths),
        'recovery_eligible_cases': sum(t['recovery_eligible'] for t in truths),
        'family_counts': {family: sum(t['family'] == family for t in truths) for family in FAMILIES},
        'robustness_cases': list(ROBUSTNESS),
        'node_count_profiles': sorted({profile[0] for profile in PROFILES}),
        'concurrent_reservation_profiles': sum(bool(t.get('concurrent_tenant')) for t in truths),
        'limitations': [
            'Synthetic, controlled evidence; not a sample of production clusters or captured live events',
            'Evaluation methods and scenario generator are project-authored, not an independent external benchmark',
            'Recovery comparison models feasibility; only the separate smoke run measures an observed local assignment',
            'KWOK assignment is not proof of application readiness or completion',
        ],
        'files_sha256': {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in sorted(folder.rglob('*.json'))},
    }
    (folder / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(f"Generated {len(rows)} v5 cases; {manifest['cause_scoring_cases']} cause-scored; no cluster calls.")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('data/v5_heldout'))
    generate(parser.parse_args().output)
