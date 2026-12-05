"""One-action recovery workflow; plan-only unless explicitly enabled."""
import argparse
import json
import os
from pathlib import Path
from time import monotonic, sleep

from collect_recovery_evidence import collect
from diagnosis_workflow import diagnose
from execution_scope import ExecutionScope
from experiment_session import ExperimentSession, ROOT
from plan_owned_taint import propose
from prepare_taint_repair import prepare
from recovery_policy import load_policy


def workflow(observe, apply, ownership, policy, folder, *, execute=False):
    """Callbacks receive a deadline; the live adapter enforces call timeouts."""
    started = monotonic()
    deadline = started + policy['limits']['recovery_timeout_seconds']
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    result = {'status': 'refused', 'action_count': 0,
              'cleanup': 'not_required_no_resources_created',
              'application_completion_verified': False}

    def save(name, value):
        with (folder / name).open('x') as stream:
            json.dump(value, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())

    def check_budget():
        if monotonic() >= deadline:
            raise TimeoutError('Recovery time budget exhausted')

    try:
        original = observe(deadline)
        save('before.json', original)
        check_budget()
        plan = propose(original, ownership, policy)
        save('plan.json', plan)
        if plan['status'] != 'proposed':
            result.update(status=plan['status'], reason=plan['reason'])
            return result
        fresh = observe(deadline)
        save('fresh.json', fresh)
        check_budget()
        prepared = prepare(plan, original, fresh, ownership, policy)
        save('validation.json', prepared)
        if prepared['status'] != 'patch_prepared_plan_only':
            result.update(status=prepared['status'], reason=prepared['reason'])
            return result
        if not execute:
            result.update(status='planned', reason='Execution disabled')
            return result

        check_budget()
        action = prepared['actions'][0]
        # This persisted intent also covers ambiguous API timeouts. Never retry.
        save('action-intent.json', {'action': action, 'patch': prepared['patch']})
        result['action_count'] = 1
        apply(action, prepared['patch'], deadline)
        result['action_response_received'] = True
        sequence = 0
        while True:
            check_budget()
            after = observe(deadline)
            sequence += 1
            save(f'after-{sequence}.json', after)
            check_budget()
            old_job, job = original['job'], after['job']
            if (job['metadata']['uid'] != old_job['metadata']['uid']
                    or job['metadata']['namespace'] != old_job['metadata']['namespace']
                    or job['spec'] != old_job['spec']):
                raise RuntimeError('Workload changed during verification')
            nodes = [n for n in after['nodes']['items']
                     if n['metadata']['name'] == action['node']]
            if len(nodes) != 1 or nodes[0]['metadata']['uid'] != action['node_uid']:
                raise RuntimeError('Repair node identity changed')
            node = nodes[0]
            labels = node['metadata'].get('labels', {})
            if (labels.get('recovery.volcano-project/demo-run') != action['ownership_identity']
                    or labels.get(policy['experiment_label_key']) != action['experiment']):
                raise RuntimeError('Repair node ownership changed')
            removed = not any(t.get('key') == action['taint']['key']
                              for t in node.get('spec', {}).get('taints', []))
            diagnosis = diagnose(after)
            if removed and diagnosis['scheduling_action']['decision'] == 'no_scheduling_repair':
                result.update(status='successful_repair',
                              reason='Owned taint absent and no waiting/missing replicas observed')
                return result
            sleep(min(1, max(0, deadline - monotonic())))
    except Exception as error:
        result.update(status='execution_failure' if result['action_count'] else 'refused',
                      reason=f'{type(error).__name__}: {error}',
                      requires_inspection=bool(result['action_count']))
        return result
    finally:
        result['elapsed_seconds'] = round(monotonic() - started, 3)
        save('result.json', result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--namespace', required=True)
    parser.add_argument('--job', required=True)
    parser.add_argument('--ownership', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    policy = load_policy()
    scope = ExecutionScope(policy['context'], args.namespace)
    if args.execute:
        if (ROOT / 'LIVE_EXPERIMENTS_PAUSED').exists():
            parser.error('Live experiments remain paused')
        permission = json.loads((ROOT / 'deploy/taint-execution-policy.json').read_text())
        expected = {'schema_version': 1, 'enabled': True, 'context': scope.context,
                    'allowed_action': 'remove_owned_test_taint', 'max_actions': 1}
        if permission != expected:
            parser.error('Bounded taint execution policy is not enabled')
    ownership = json.loads(args.ownership.read_text())
    with ExperimentSession(scope) as session:
        def apply(action, patch, deadline):
            if not args.execute:
                raise RuntimeError('Execution disabled')
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError('Action budget exhausted')
            return session.command('patch', 'node', action['node'], '--type=json',
                                   '-p', json.dumps(patch), cluster_scoped=True,
                                   timeout=min(20, remaining))
        result = workflow(lambda deadline: collect(args.namespace, args.job, deadline=deadline),
                          apply, ownership, policy, args.output_dir, execute=args.execute)
        print(json.dumps(result, indent=2))
        if result['status'] == 'execution_failure':
            raise RuntimeError('Repair failed; inspect evidence before another experiment')
        return 0 if result['status'] in ('planned', 'no_action', 'successful_repair') else 2


if __name__ == '__main__':
    raise SystemExit(main())
