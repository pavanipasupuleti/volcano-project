#!/usr/bin/env python3
"""One supervised, isolated KWOK fixture using the common recovery workflow.

The case selects test setup only. The recovery engine receives observations and
creation provenance, never the case name. Global experiment pause is retained.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys
from time import monotonic, sleep
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from collect_recovery_evidence import collect
from execution_scope import ExecutionScope
from experiment_session import ExperimentSession
from recovery_executor import RecoveryExecutor, finalize
from recovery_orchestrator import run, daemon_profile
from recovery_policy import load_policy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', choices=['cpu','memory','taint','mixed','gang','healthy','unsupported'], required=True)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--timing', action='store_true', help='Record separate workflow stage timings')
    parser.add_argument('--diagnostic-patches', action='store_true', help='Retain before/failed-after node update evidence')
    parser.add_argument('--output-parent', type=Path, default=ROOT/'outputs')
    args = parser.parse_args()
    if not args.execute:
        print('Review only: creates one private test namespace, one KWOK baseline and one Job; runs evidence-driven recovery; cleans up owned resources.')
        return 0
    if not (ROOT / 'LIVE_EXPERIMENTS_PAUSED').is_file():
        parser.error('This supervised smoke entry requires the global pause to remain in place')
    policy = load_policy()
    experiment = 'smoke-' + uuid.uuid4().hex[:12]
    namespace = 'recovery-' + experiment
    args.output_parent.mkdir(parents=True, exist_ok=True)
    folder = args.output_parent / ('connected-' + experiment)
    folder.mkdir()
    experiment_started = monotonic()
    setup_started = experiment_started
    summary = {'case': args.case, 'status':'setup_failure', 'cleanup':'pending',
               'application_completion_verified':False, 'evidence':str(folder)}
    print('Context:', policy['context'], '\nNamespace:', namespace, '\nEvidence:', folder, flush=True)
    with ExperimentSession(ExecutionScope(policy['context'], namespace)) as session:
        executor_class = RecoveryExecutor
        if args.diagnostic_patches:
            from recovery_executor_observed import ObservedRecoveryExecutor
            executor_class = ObservedRecoveryExecutor
        executor = executor_class(session, policy, experiment, folder)
        try:
            deadline = monotonic()+120
            executor.create('namespaces', {'apiVersion':'v1','kind':'Namespace','metadata':{'name':namespace}}, deadline)
            taints = [deepcopy(policy['required_simulation_taint'])]
            if args.case in ('taint','mixed'):
                taints.append(deepcopy(policy['removable_taints'][0]))
            if args.case == 'unsupported':
                taints.append({'key':'external/restriction','value':'true','effect':'NoSchedule'})
            capacity = {'cpu':'4','memory':'8Gi','pods':'110'}
            candidate = {'apiVersion':'v1','kind':'Node',
                         'metadata':{'name':'baseline-'+experiment, 'annotations':{'kwok.x-k8s.io/node':'fake'},
                                     'labels':{'type':'kwok','kubernetes.io/os':'linux'}},
                         'spec':{'taints':taints},
                         'status':{'capacity':capacity,'allocatable':capacity,
                                   'addresses':[{'type':'Hostname','address':'baseline-'+experiment}]}}
            node = executor.initialize_node(candidate, deadline)
            executor.uncordon(node, deadline)
            # Wait for controller taints and baseline system reservations to settle.
            previous = None
            while monotonic() < deadline:
                snapshot = collect(namespace, deadline=deadline)
                node = next(n for n in snapshot['nodes']['items'] if n['metadata']['name'] == candidate['metadata']['name'])
                try:
                    profile = daemon_profile(snapshot, node['metadata']['name'])
                except ValueError:
                    sleep(1)
                    continue
                if profile == previous and node['spec'].get('taints', []) == taints:
                    break
                previous = profile
                sleep(2)
            else:
                raise TimeoutError('Baseline did not settle')
            requests = {'cpu':'16' if args.case in ('cpu','mixed') else '1',
                        'memory':'16Gi' if args.case == 'memory' else '32Mi'}
            replicas = 5 if args.case == 'gang' else 1
            job = {'apiVersion':'batch.volcano.sh/v1alpha1','kind':'Job',
                   'metadata':{'name':'workload','namespace':namespace},
                   'spec':{'schedulerName':'volcano','minAvailable':replicas,
                           'tasks':[{'name':'worker','replicas':replicas,'template':{'spec':{
                               'restartPolicy':'Never',
                               'nodeSelector':{'type':'kwok',policy['experiment_label_key']:experiment},
                               'tolerations':[policy['required_simulation_taint']],
                               'containers':[{'name':'pause','image':'registry.k8s.io/pause:3.10',
                                              'resources':{'requests':requests}}]}}}]}}
            submitted_at = monotonic()
            executor.create('jobs.batch.volcano.sh', job, deadline)
            # Wait for admitted pods; do not plan from an unobserved template.
            while monotonic() < deadline:
                snapshot = collect(namespace, 'workload', deadline=deadline)
                from volcano_job_adapter import map_job_replicas
                if map_job_replicas(snapshot)['counts']['missing'] == 0:
                    break
                sleep(1)
            else:
                raise TimeoutError('Workload admission timed out')
            setup_finished = monotonic()
            if args.timing:
                from recovery_timing import run_timed
                result = run_timed(lambda end: collect(namespace, 'workload', deadline=end),
                                   executor, policy, folder / 'workflow', execute=True,
                                   submitted_at=submitted_at)
                result['timings']['setup_s'] = setup_finished-setup_started
            else:
                result = run(lambda end: collect(namespace, 'workload', deadline=end),
                             executor, policy, folder / 'workflow', execute=True)
            summary.update(result)
        except (Exception, KeyboardInterrupt) as error:
            summary.update(status='execution_failure', reason=f'{type(error).__name__}: {error}')
        finally:
            cleanup_started = monotonic()
            summary = finalize(executor, summary)
            if args.timing:
                timing = summary.setdefault('timings', {'schema_version':1, 'incomplete':True})
                timing['cleanup_s'] = monotonic()-cleanup_started
                timing['experiment_wall_s'] = monotonic()-experiment_started
            (folder / 'result.json').write_text(json.dumps(summary, indent=2)+'\n')
            print(json.dumps(summary, indent=2), flush=True)
        expected = 'refused' if args.case == 'unsupported' else 'no_action' if args.case == 'healthy' else 'successful_repair'
        correct_refusal = (args.case != 'unsupported' or
                           ('Unowned or unsupported taint' in summary.get('reason', '')
                            and summary.get('action_count') == 0))
        if summary['status'] != expected or summary['cleanup'] != 'verified' or not correct_refusal:
            raise RuntimeError('Smoke acceptance failed; preserve evidence and session journal')
    print('PASS: connected workflow outcome and cleanup verified. Global pause remains.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
