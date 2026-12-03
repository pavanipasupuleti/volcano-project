#!/usr/bin/env python3
"""Repeat the three existing demos; review by default. Stop on any failed trial."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import secrets
import statistics
import subprocess
import sys
import time

from live_cpu_recovery import ROOT, CONTEXT, RUN_LABEL, command, get, require, save, ready, wait_for, load_policy, collect

SCENARIOS = ('cpu', 'taint', 'mixed')


def baseline_trial(folder, token, invoke):
    """Provide the CPU demo's setup; never clean it if child cleanup is uncertain."""
    experiment = 'cpu-' + ''.join(str(secrets.randbelow(10)) for _ in range(10))
    namespace, node = 'recovery-' + experiment, 'baseline-' + experiment
    policy = load_policy()
    labels = {policy['experiment_label_key']: experiment, RUN_LABEL: token}
    folder.mkdir()
    (folder / 'experiment.txt').write_text(
        f'experiment={experiment}\nnamespace={namespace}\nbaseline_node={node}\n')
    records = []
    safe_cleanup = True
    def create(resource, manifest):
        name = manifest['metadata']['name']
        require(get(resource, name) is None, 'Setup name collision')
        manifest['metadata'].setdefault('labels', {}).update(labels)
        record = {'resource': resource, 'name': name}
        records.append(record)
        save(folder, 'setup-created.json', records)
        obj = json.loads(command('create', '-f', '-', '-o', 'json', body=manifest))
        record['uid'] = obj['metadata']['uid']
        save(folder, 'setup-created.json', records)
        return obj
    try:
        create('namespaces', {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': namespace}})
        n = create('nodes', {'apiVersion': 'v1', 'kind': 'Node', 'metadata': {
            'name': node, 'annotations': {'kwok.x-k8s.io/node': 'fake'},
            'labels': {'type': 'kwok', 'kubernetes.io/os': 'linux',
                       'kubernetes.io/arch': 'arm64', 'kubernetes.io/hostname': node}},
            'spec': {'unschedulable': True, 'taints': [policy['required_simulation_taint']]}})
        uid = n['metadata']['uid']
        wait_for(lambda: ready(get('nodes', node)), 60, 'Baseline readiness timeout')
        capacity = {'cpu': '4', 'memory': '8Gi', 'pods': '110'}
        command('patch', 'node', node, '--subresource=status', '--type=json', '-p', json.dumps([
            {'op': 'test', 'path': '/metadata/uid', 'value': uid},
            {'op': 'add', 'path': '/status/capacity', 'value': capacity},
            {'op': 'add', 'path': '/status/allocatable', 'value': capacity},
            {'op': 'add', 'path': '/status/addresses', 'value': [{'type': 'Hostname', 'address': node}]}]))
        command('patch', 'node', node, '--type=json', '-p', json.dumps([
            {'op': 'test', 'path': '/metadata/uid', 'value': uid},
            {'op': 'replace', 'path': '/spec/unschedulable', 'value': False}]))
        def settled_baseline():
            current = get('nodes', node)
            require(current and current['metadata']['uid'] == uid,
                    'Baseline identity changed while settling')
            save(folder, 'baseline-preflight.json', current)
            return (ready(current)
                    and not current.get('spec', {}).get('unschedulable')
                    and current.get('spec', {}).get('taints', []) == [policy['required_simulation_taint']]
                    and current.get('status', {}).get('allocatable') == capacity)
        wait_for(settled_baseline, 60, 'Baseline did not settle to the expected taints and capacity')
        # The child measures daemon overhead during its normal blocked observation.
        safe_cleanup = False
        row = invoke(['--experiment-dir', str(folder)])
        safe_cleanup = not row['cleanup_errors']
        return row
    finally:
        if safe_cleanup:
            for record in reversed(records):
                obj = get(record['resource'], record['name'])
                if obj is None:
                    continue
                meta = obj['metadata']
                require(all(meta.get('labels', {}).get(k) == v for k, v in labels.items()), 'Setup cleanup ownership mismatch')
                require(meta['uid'] == record.get('uid', meta['uid']), 'Setup cleanup UID mismatch')
                command('delete', '--raw', f"/api/v1/{record['resource']}/{record['name']}", '-f', '-', body={
                    'apiVersion': 'v1', 'kind': 'DeleteOptions', 'preconditions': {'uid': meta['uid']},
                    'propagationPolicy': 'Foreground'})
                wait_for(lambda: get(record['resource'], record['name']) is None, 60, 'Setup cleanup timeout')
            save(folder, 'setup-cleanup.json', {'complete': True})
        else:
            save(folder, 'setup-cleanup.json', {'complete': False, 'reason': 'Child outcome/cleanup uncertain; retained setup for inspection'})


def orphaned_assignments(evidence):
    nodes = {n['metadata']['name'] for n in evidence['nodes']['items']}
    return [{'namespace': p['metadata'].get('namespace', 'default'),
             'pod': p['metadata']['name'], 'node': p['spec']['nodeName']}
            for p in evidence['pods']['items']
            if p['spec'].get('nodeName') and p['spec']['nodeName'] not in nodes
            and p.get('status', {}).get('phase') not in ('Succeeded', 'Failed')]


def wait_for_cleanup_settlement(folder, label):
    def settled():
        orphaned = orphaned_assignments(collect())
        save(folder, label + '-cleanup-settlement.json', {'orphaned_assignments': orphaned})
        return not orphaned
    wait_for(settled, 90, 'Pods still reference deleted nodes; stop and inspect cleanup-settlement evidence')


def aggregate(rows):
    result = {}
    for scenario in SCENARIOS:
        selected = [r for r in rows if r['scenario'] == scenario]
        entry = {'attempts': len(selected), 'successes': sum(r['success'] for r in selected),
                 'failures': sum(not r['success'] for r in selected), 'timings': {}}
        for metric in ('recovery_wall_seconds', 'taint_patch_to_assignment_seconds'):
            values = [r[metric] for r in selected if r['success'] and metric in r]
            if values:
                entry['timings'][metric] = {'n': len(values), 'mean': statistics.mean(values),
                    'median': statistics.median(values), 'min': min(values), 'max': max(values)}
        result[scenario] = entry
    return result


def main():
    if (Path(__file__).resolve().parents[1] / "LIVE_EXPERIMENTS_PAUSED").exists():
        raise RuntimeError("Live experiments are paused pending safety review")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--additional-trials', type=int, default=4)
    args = parser.parse_args()
    require(1 <= args.additional_trials <= 4, 'Choose 1 to 4 additional trials per scenario')
    print(f'Context: {CONTEXT}\nAdditional trials per scenario: {args.additional_trials}')
    print('Reuses unchanged CPU, taint and mixed demos. Creates only isolated experiment resources.')
    print('Deletes only owned resources with UID checks. Stops on any failure or uncertain cleanup.')
    if not args.execute:
        print('REVIEW MODE: no cluster calls or files created. --execute starts the batch.')
        return 0
    # Validate historical evidence before creating any cluster resources.
    rows = []
    for scenario in SCENARIOS:
        summary = json.loads((ROOT / f'results/recovery/{scenario}-first-run.json').read_text())
        evidence = ROOT / summary['evidence_directory']
        for name, digest in summary['evidence_sha256'].items():
            require(hashlib.sha256((evidence / name).read_bytes()).hexdigest() == digest,
                    f'Historical evidence missing or changed: {scenario}/{name}')
        require(summary['scheduled'] and not summary['script_cleanup_errors'], 'Historical trial unsuccessful')
        row = {'scenario': scenario, 'trial': 1, 'historical': True, 'success': True,
               'evidence_directory': str(evidence), 'cleanup_errors': []}
        for key in ('recovery_wall_seconds', 'taint_patch_to_assignment_seconds'):
            if key in summary: row[key] = summary[key]
        rows.append(row)
    token = secrets.token_hex(6)
    folder = ROOT / 'outputs' / ('recovery-evaluation-' + token)
    folder.mkdir()
    print('Batch evidence:', folder, flush=True)
    report = {'started_utc': datetime.now(timezone.utc).isoformat(), 'rows': rows,
              'status': 'running', 'limitations': [
                  'Small controlled KWOK scheduling sample; not production or general-fault success rates',
                  'Timings differ by scenario; mixed total includes deliberate observation delay',
                  'CPU setup recreated each trial; original first trial used manually created setup',
                  'Historical trials counted once after evidence hash verification']}
    def checkpoint():
        report['summary'] = aggregate(rows)
        save(folder, 'evaluation.json', report)
    checkpoint()
    try:
        for scenario in SCENARIOS:
            for trial in range(2, args.additional_trials + 2):
                print(f'Waiting for cleanup to settle before {scenario}, trial {trial}', flush=True)
                wait_for_cleanup_settlement(folder, f'{scenario}-{trial}-before')
                print(f'Running {scenario}, trial {trial}', flush=True)
                row = {'scenario': scenario, 'trial': trial, 'historical': False, 'success': False,
                       'cleanup_errors': [], 'error': 'Trial interrupted before result recorded'}
                rows.append(row)
                checkpoint()
                def invoke(extra):
                    from recovery_session import run_nested_demo
                    proc = run_nested_demo(ROOT / f'scripts/live_{scenario}_recovery.py',
                                           [*extra, '--execute'])
                    (folder / f'{scenario}-{trial}.log').write_text(proc.stdout + '\n' + proc.stderr)
                    paths = [line[len('Evidence: '):] for line in proc.stdout.splitlines() if line.startswith('Evidence: ')]
                    require(len(paths) == 1, 'Demo returned no unique evidence path; inspect log before cleanup')
                    evidence = Path(paths[0]).resolve()
                    require(evidence.is_relative_to(ROOT / 'outputs'), 'Unexpected evidence path')
                    outcome = json.loads((evidence / 'result.json').read_text())
                    row.update(evidence_directory=str(evidence), cleanup_errors=outcome['cleanup_errors'],
                               error=outcome['error'], returncode=proc.returncode)
                    row['success'] = proc.returncode == 0 and outcome['scheduled'] and not row['error'] and not row['cleanup_errors']
                    if scenario == 'mixed':
                        row['success'] = row['success'] and outcome.get('blocked_after_capacity_addition') is True
                    for key in ('recovery_wall_seconds', 'taint_patch_to_assignment_seconds'):
                        if key in outcome: row[key] = outcome[key]
                    row['evidence_sha256'] = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(evidence.glob('*.json'))}
                    return row
                try:
                    if scenario == 'cpu': baseline_trial(folder / f'cpu-setup-{trial}', token, invoke)
                    else: invoke([])
                    wait_for_cleanup_settlement(folder, f'{scenario}-{trial}-after')
                except (Exception, KeyboardInterrupt) as error:
                    row['success'] = False
                    row['error'] = f'{type(error).__name__}: {error}'
                    row['cleanup_requires_inspection'] = True
                    raise
                finally:
                    checkpoint()
                require(row['success'], 'Trial failed; stopping batch. Inspect evidence before rerunning.')
        report['status'] = 'complete'
    except (Exception, KeyboardInterrupt) as error:
        report['status'] = 'stopped'
        report['error'] = f'{type(error).__name__}: {error}'
    finally:
        report['finished_utc'] = datetime.now(timezone.utc).isoformat()
        checkpoint()
        print(json.dumps(report['summary'], indent=2))
        print('Status:', report['status'])
        print('Report:', folder / 'evaluation.json')
    return 0 if report['status'] == 'complete' else 1


if __name__ == '__main__':
    from recovery_session import recovery_launch
    raise SystemExit(recovery_launch(main))
