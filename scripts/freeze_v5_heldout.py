#!/usr/bin/env python3
"""Freeze diagnosis/recovery code before generating the v5 held-out cases."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    'src/analyze_recovery_job.py', 'src/baseline_detector.py',
    'src/diagnosis_workflow.py', 'src/evaluation_diagnosis.py',
    'src/group_placement.py', 'src/node_eligibility.py',
    'src/plan_node_additions.py', 'src/recovery_candidates.py',
    'src/recovery_executor.py', 'src/recovery_orchestrator.py',
    'src/recovery_policy.py', 'src/resource_accounting.py',
    'src/resource_quantities.py', 'src/score_diagnoser.py',
    'src/simulate_recovery.py', 'src/validate_repair.py',
    'src/volcano_job_adapter.py', 'deploy/recovery-policy.json',
    'scripts/generate_v5_heldout.py', 'scripts/evaluate_v5_heldout.py',
    'scripts/evaluate_v3_preliminary.py', 'scripts/freeze_v5_heldout.py',
)


def sha(path):
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'data/v5_heldout')
    parser.add_argument('--seed', type=int, default=20261207)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    missing = [name for name in SOURCES if not (ROOT / name).is_file()]
    if missing:
        raise SystemExit('Missing freeze source: ' + ', '.join(missing))
    try:
        revision = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT,
                                  capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        revision = 'unavailable'
    freeze = {
        'schema_version': 1,
        'dataset_version': 'v5',
        'frozen_at': datetime.now(timezone.utc).isoformat(),
        'purpose': 'Larger held-out controlled synthetic evaluation; separate from v1/v2/v3',
        'seed': args.seed,
        'planned_cases': 8 * 8 + 4,
        'cause_scoring_cases': 7 * 8,
        'recovery_eligible_cases': 6 * 8,
        'families': ['cpu', 'memory', 'selector', 'taint', 'gang', 'mixed', 'healthy', 'unsupported'],
        'robustness': ['stale', 'api_failure', 'delayed_assignment', 'node_not_ready'],
        'cluster_node_counts': [2, 3, 4],
        'diagnosis_methods': ['message_baseline', 'structural', 'without_reservations', 'without_selectors_taints'],
        'recovery_methods': ['no_action', 'fixed_one_node', 'evidence_driven'],
        'git_revision_at_freeze': revision,
        'source_sha256': {name: sha(name) for name in SOURCES},
    }
    (args.output / 'freeze.json').write_text(json.dumps(freeze, indent=2) + '\n')
    print('Frozen held-out v5 before case generation.')
    print('Cases:', freeze['planned_cases'])
    print('Source files:', len(SOURCES))
    print('Freeze:', args.output / 'freeze.json')


if __name__ == '__main__':
    main()
