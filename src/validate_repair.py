"""Revalidate a taint proposal against recent evidence; never execute it."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from diagnosis_workflow import diagnose
from plan_owned_taint import propose
from recovery_policy import load_policy


def timestamp(value):
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('Evidence timestamp must include a timezone')
    return parsed


def validate(plan, original, fresh, ownership, policy, *, now=None):
    result = {'status': 'refused', 'reason': '', 'actions': [],
              'execution_authorized': False}
    try:
        now = now if now is not None else datetime.now(timezone.utc)
        started = timestamp(fresh['collection_started_at'])
        finished = timestamp(fresh['collection_finished_at'])
        budget = policy['limits']['observation_timeout_seconds']
        if not started <= finished <= now or (now - started).total_seconds() > budget:
            raise ValueError('Evidence is stale, future-dated, or collected too slowly')
        if plan['status'] != 'proposed' or len(plan['actions']) != 1:
            raise ValueError('Expected one proposed repair')
        if plan['diagnosis']['evidence']['sha256'] != diagnose(original)['evidence']['sha256']:
            raise ValueError('Original evidence does not match the proposal')
        for key in ('context', 'namespace'):
            if original.get(key) != fresh.get(key) or not fresh.get(key):
                raise ValueError(f'Evidence {key} changed or is missing')
        if fresh['context'] != policy['context']:
            raise ValueError('Context differs from policy')
        old_job, new_job = original['job'], fresh['job']
        for key in ('uid', 'name', 'namespace'):
            if old_job['metadata'][key] != new_job['metadata'][key]:
                raise ValueError(f'Job identity changed: {key}')
        if old_job['spec'] != new_job['spec']:
            raise ValueError('Workload specification changed; diagnose again')
        renewed = propose(fresh, ownership, policy)
        if renewed['status'] == 'no_action':
            result.update(status='no_action', reason=renewed['reason'])
            return result
        if renewed['status'] != 'proposed':
            raise ValueError('Fresh planning refused: ' + renewed['reason'])
        for key in ('action', 'node', 'node_uid', 'taint', 'ownership_identity', 'experiment'):
            if plan['actions'][0][key] != renewed['actions'][0][key]:
                raise ValueError(f'Repair target changed: {key}')
        result.update(status='validated_plan_only',
                      reason='Repair remains feasible under supported checks on recent evidence',
                      actions=renewed['actions'],
                      validated_at=now.isoformat(),
                      evidence_sha256=renewed['diagnosis']['evidence']['sha256'])
    except (KeyError, ValueError, TypeError, AttributeError) as error:
        result['reason'] = f'{type(error).__name__}: {error}'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('plan', 'original', 'fresh', 'ownership', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output exists; choose a new path')
    read = lambda path: json.loads(path.read_text())
    result = validate(read(args.plan), read(args.original), read(args.fresh),
                      read(args.ownership), load_policy())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x') as stream:
        json.dump(result, stream, indent=2)
    print('Validation:', result['status'])
    print('Reason:', result['reason'])
    print('Saved:', args.output)


if __name__ == '__main__':
    main()
