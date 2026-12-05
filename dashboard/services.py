"""Data and process adapters for the single Volcano Streamlit application."""
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from execution_scope import ExecutionScope
from kube import kubectl_json


def read_json(path):
    return json.loads(Path(path).read_text())


def settings():
    return read_json(ROOT / 'dashboard/settings.json')


def policy():
    return read_json(ROOT / settings()['policy'])


def context():
    return os.environ.get('VOLCANO_CONTEXT') or policy()['context']


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def cluster_snapshot():
    """Explicit-context reads only. API errors propagate, never become empty lists."""
    scope = ExecutionScope(context(), 'default')
    common = {'scope': scope, 'timeout': 10}
    nodes = kubectl_json('get', 'nodes', '--request-timeout=8s', cluster_scoped=True, **common)
    pods = kubectl_json('get', 'pods', '--request-timeout=8s', all_namespaces=True, **common)
    jobs = kubectl_json('get', 'jobs.batch.volcano.sh', '--request-timeout=8s', all_namespaces=True, **common)
    for result in (nodes, pods, jobs):
        if not isinstance(result.get('items'), list):
            raise ValueError('API response is missing an items list')
    return {'context': scope.context, 'observed_at': now(), 'nodes': nodes, 'pods': pods, 'jobs': jobs}


def diagnose_live(namespace, name):
    from diagnosis_workflow import diagnose
    scope = ExecutionScope(context(), namespace)
    start = now()
    before = kubectl_json('get', 'jobs.batch.volcano.sh', name, '--request-timeout=8s', scope=scope, timeout=10)
    snapshot = cluster_snapshot()
    after = kubectl_json('get', 'jobs.batch.volcano.sh', name, '--request-timeout=8s', scope=scope, timeout=10)
    if before['metadata']['uid'] != after['metadata']['uid'] or before['spec'] != after['spec']:
        raise ValueError('Job changed during observation. Refresh before diagnosis.')
    evidence = {'context': scope.context, 'namespace': namespace, 'job': after,
                'nodes': snapshot['nodes'], 'pods': snapshot['pods'],
                'collection_started_at': start, 'collection_finished_at': now()}
    return diagnose(evidence)


def experiments():
    cfg = settings()
    return read_json(ROOT / cfg['metrics']), read_json(ROOT / cfg['timing'])


def performance_data():
    """Load captured recovery timings and environment metadata for the dashboard.

    Keep absent measurements as None. The mixed campaign is authoritative for
    its three repetitions; standalone timed recovery runs are appended once by
    run ID so the dashboard can show newer CPU smoke runs without duplication.
    """
    cfg = settings()
    report = read_json(ROOT / cfg['timing'])
    rows = [dict(row) for row in report.get('rows', [])]
    known = {row.get('run_id') for row in rows if row.get('run_id')}
    for result_path in (ROOT / 'outputs').glob('connected-smoke-*/result.json'):
        try:
            result = read_json(result_path)
        except (OSError, ValueError):
            continue
        timing = result.get('timings') or {}
        run_id = result_path.parent.name
        if run_id in known or timing.get('schema_version') != 1:
            continue
        stages = timing.get('stages') or {}
        capacity = timing.get('confirmed_added_capacity') or {}
        rows.append({
            'run_id': run_id,
            'case': result.get('case', 'unknown'),
            'status': result.get('status', 'unknown'),
            'cleanup': result.get('cleanup', 'unknown'),
            'action_count': result.get('action_count'),
            'confirmed_added_nodes': capacity.get('nodes', result.get('added_nodes')),
            'confirmed_added_cpu_m': capacity.get('cpu_m', result.get('added_cpu_m')),
            'confirmed_added_memory_bytes': capacity.get('memory_bytes', result.get('added_memory_bytes')),
            **{key: stages.get(key) for key in (
                'observation_s', 'validation_observation_s', 'diagnosis_s',
                'planning_exclusive_s', 'validation_compute_s', 'action_s')},
            **{key: timing.get(key) for key in (
                'workflow_wall_s', 'submission_to_detection_s',
                'detection_to_assignment_observed_s',
                'first_action_to_assignment_observed_s', 'setup_s',
                'cleanup_s', 'experiment_wall_s')},
            'assignment_observed': timing.get('assignment_observed'),
            'application_ready_s': timing.get('application_ready_s'),
            'application_completion_s': timing.get('application_completion_s'),
            'source': 'Standalone timed run',
        })
    for row in rows:
        row.setdefault('source', 'Mixed-fault timing campaign')
        row.setdefault('assignment_observed', row.get('status') == 'successful_repair')
        row.setdefault('application_ready_s', None)
        row.setdefault('application_completion_s', None)
    rows.sort(key=lambda row: (row.get('case', ''), row.get('run_id', '')))
    environment_path = ROOT / cfg.get('environment', '') if cfg.get('environment') else None
    environment = read_json(environment_path) if environment_path and environment_path.is_file() else {}
    toolchain_path = ROOT / cfg.get('cluster_toolchain', '') if cfg.get('cluster_toolchain') else None
    environment['supplemental_cluster_toolchain'] = (
        read_json(toolchain_path) if toolchain_path and toolchain_path.is_file() else {}
    )
    return report, rows, environment


def dataset(name):
    path = ROOT / settings()['datasets'][name]
    if path.suffix == '.json':
        return read_json(path)
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


def recovery_runs():
    cfg = settings()
    directories = list((ROOT / 'outputs').glob('connected-smoke-*'))
    directories += list((ROOT / cfg['campaign']).glob('runs/*/connected-smoke-*'))
    directories += list((ROOT / cfg['jobs']).glob('*/runs/connected-smoke-*'))
    result = []
    unresolved = []
    for journal in journal_paths():
        try:
            namespace = read_json(journal).get('namespace', '')
            if namespace:
                unresolved.append(namespace.rsplit('-', 1)[-1])
        except (ValueError, OSError):
            unresolved.append('')
    for folder in set(directories):
        path = folder / 'result.json'
        if path.is_file():
            try:
                row = read_json(path)
                item = {'id': folder.name, 'folder': folder, 'modified': path.stat().st_mtime, **row}
                token = folder.name.rsplit('-', 1)[-1]
                if token and token in unresolved:
                    item['cleanup'] = 'unverified_safety_journal'
                    item['cleanup_reason'] = 'An active session journal remains; cleanup could not be confirmed.'
                result.append(item)
            except (ValueError, OSError):
                result.append({'id': folder.name, 'folder': folder, 'modified': path.stat().st_mtime,
                               'case': 'unknown', 'status': 'unreadable_result', 'cleanup': 'unknown'})
    return sorted(result, key=lambda r: r['modified'], reverse=True)


def recovery_frames(folder):
    frames = []
    workflow = Path(folder) / 'workflow'
    for path in sorted(workflow.glob('*-observation.json'), key=lambda p: int(p.name.split('-')[0])):
        sequence = path.name.split('-')[0]
        frame = {'sequence': int(sequence), 'evidence': read_json(path)}
        for key, suffix in [('plan', 'plan'), ('intent', 'action-intent')]:
            candidate = workflow / f'{sequence}-{suffix}.json'
            frame[key] = read_json(candidate) if candidate.exists() else None
        frames.append(frame)
    return frames


def journal_paths():
    return list((ROOT / 'outputs/experiment-safety').glob('*.active.json'))


def dashboard_jobs():
    rows = []
    for path in (ROOT / settings()['jobs']).glob('*/process.json'):
        try:
            row = read_json(path)
            row['folder'] = path.parent
            if row['status'] in ('starting', 'running'):
                pid = row.get('pid')
                if pid:
                    try:
                        os.kill(pid, 0)
                    except ProcessLookupError:
                        row['status'] = 'interrupted'
            rows.append(row)
        except (ValueError, OSError):
            rows.append({'id': path.parent.name, 'status': 'unreadable', 'folder': path.parent})
    return sorted(rows, key=lambda x: x['id'], reverse=True)


CASES = {'cpu': 'CPU shortage', 'memory': 'Memory shortage', 'taint': 'Taint restriction',
         'mixed': 'CPU + taint', 'gang': 'Gang placement', 'healthy': 'Healthy workload',
         'unsupported': 'Unowned restriction'}


def start_recovery(case):
    """Only the existing bounded isolated runner is callable; never arbitrary shell input."""
    if case not in CASES:
        raise ValueError('Unknown recovery scenario')
    if context() != policy()['context']:
        raise ValueError('Selected context differs from the recovery policy')
    if not (ROOT / 'LIVE_EXPERIMENTS_PAUSED').is_file():
        raise ValueError('The supervised runner requires the global pause marker')
    from experiment_lock import experiment_lock
    jobs = ROOT / settings()['jobs']
    jobs.mkdir(parents=True, exist_ok=True)
    with experiment_lock(jobs / 'launch.lock'):
        if any(r['status'] in ('starting', 'running', 'interrupted', 'unreadable') for r in dashboard_jobs()):
            raise RuntimeError('An existing dashboard run needs to finish or be inspected')
        if journal_paths():
            raise RuntimeError('An unresolved experiment journal blocks a new run')
        job_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
        folder = jobs / job_id
        folder.mkdir()
        (folder / 'process.json').write_text(json.dumps({'id': job_id, 'case': case, 'status': 'starting', 'started_at': now()}))
        try:
            with (folder / 'runner.log').open('x') as log:
                subprocess.Popen([sys.executable, str(ROOT / 'dashboard/run_job.py'), '--folder', str(folder), '--case', case],
                                 cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                                 env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
        except Exception as error:
            (folder / 'process.json').write_text(json.dumps({'id': job_id, 'case': case, 'status': 'launch_failure', 'error': str(error)}))
            raise
        return folder
