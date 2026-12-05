"""Prepare an exact guarded patch after revalidation. No Kubernetes calls."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path

from plan_owned_taint import propose
from recovery_policy import load_policy
from validate_repair import validate, timestamp


def prepare(plan, original, fresh, ownership, policy, *, now=None):
    clock = now if now is not None else datetime.now(timezone.utc)
    result = validate(plan, original, fresh, ownership, policy, now=clock)
    result['patch'] = []
    if result['status'] != 'validated_plan_only':
        return result
    action = result['actions'][0]
    node = next(n for n in fresh['nodes']['items']
                if n['metadata']['uid'] == action['node_uid'])
    taints = node.get('spec', {}).get('taints', [])
    index = taints.index(action['taint'])
    meta = node['metadata']
    result.update(
        status='patch_prepared_plan_only',
        patch=[
            {'op': 'test', 'path': '/metadata/uid', 'value': meta['uid']},
            {'op': 'test', 'path': '/metadata/resourceVersion', 'value': meta['resourceVersion']},
            {'op': 'test', 'path': '/metadata/labels', 'value': deepcopy(meta.get('labels', {}))},
            {'op': 'test', 'path': '/spec/taints', 'value': deepcopy(taints)},
            {'op': 'remove', 'path': f'/spec/taints/{index}'},
        ],
        execution_authorized=False,
        limitation='Proposal only; executor must reobserve and revalidate immediately before mutation.',
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('original', 'fresh', 'ownership', 'output'):
        parser.add_argument('--' + field, type=Path, required=True)
    parser.add_argument('--historical-replay', action='store_true',
                        help='Evaluate at the saved collection time; never authorizes execution')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output exists; choose a new path')
    read = lambda path: json.loads(path.read_text())
    original, fresh, ownership = read(args.original), read(args.fresh), read(args.ownership)
    policy = load_policy()
    plan = propose(original, ownership, policy)
    if plan['status'] == 'proposed':
        now = timestamp(fresh['collection_finished_at']) if args.historical_replay else None
        result = prepare(plan, original, fresh, ownership, policy, now=now)
    else:
        result = plan
    result['evaluation_mode'] = 'historical_replay' if args.historical_replay else 'current_time_validation'
    result['execution_authorized'] = False
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x') as stream:
        json.dump(result, stream, indent=2)
    print('Result:', result['status'])
    print('Mode:', result['evaluation_mode'])
    print('Execution authorized: False')
    print('Saved:', args.output)


if __name__ == '__main__':
    main()
