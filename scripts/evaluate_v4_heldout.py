#!/usr/bin/env python3
"""Run matched, offline diagnosis and modeled-recovery comparisons on v4."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluation_diagnosis import METHODS, predict
from evaluate_v3_preliminary import recovery_prediction
from recovery_policy import load_policy
from score_diagnoser import evaluate


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_csv(path, rows, fields):
    with Path(path).open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def wilson(successes, total, z=1.959963984540054):
    if total == 0:
        return {'lower': None, 'upper': None}
    p = successes / total
    den = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / den
    half = z * ((p * (1 - p) / total + z * z / (4 * total * total)) ** 0.5) / den
    return {'lower': max(0.0, centre - half), 'upper': min(1.0, centre + half)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, default=ROOT / 'data/v4_heldout')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    folder = args.dataset
    manifest = json.loads((folder / 'manifest.json').read_text())
    frozen = json.loads((folder / 'freeze.json').read_text())
    if frozen.get('dataset_version') != 'v4' or manifest.get('version') != 'v4':
        raise ValueError('Expected the frozen v4 held-out dataset')
    for name, digest in frozen['source_sha256'].items():
        if sha(ROOT / name) != digest:
            raise ValueError('Frozen source changed: ' + name)
    for name, digest in manifest['files_sha256'].items():
        if sha(folder / name) != digest:
            raise ValueError('Dataset changed: ' + name)
    truths = json.loads((folder / 'truth.json').read_text())
    ids = [row['run_id'] for row in truths]
    if len(ids) != len(set(ids)) or len(ids) != manifest['cases']:
        raise ValueError('Duplicate or incomplete held-out IDs')
    expected = set(ids)
    for subdir in ('snapshots', 'ownership'):
        observed = {p.stem for p in (folder / subdir).glob('*.json')}
        if observed != expected:
            raise ValueError(f'{subdir} ID coverage differs from truth')
    args.output.mkdir(parents=True, exist_ok=False)
    predictions = {method: {} for method in METHODS}
    repairs = {method: {} for method in ('no_action', 'fixed_one_node', 'evidence_driven')}
    policy = load_policy()
    # A hard guard proves the whole evaluation remains offline.
    with patch('kube.kubectl', side_effect=AssertionError('Offline evaluation forbids cluster calls')):
        for rid in ids:
            evidence = json.loads((folder / 'snapshots' / f'{rid}.json').read_text())
            ownership = json.loads((folder / 'ownership' / f'{rid}.json').read_text())
            for method in METHODS:
                predictions[method][rid] = predict(evidence, method, manifest['reference_time'])
            for method in repairs:
                repairs[method][rid] = recovery_prediction(
                    evidence, ownership, method, policy, manifest['reference_time'])

    scored = {t['run_id']: ('mixed_cause' if len(t['causes']) > 1 else t['causes'][0], set(t['causes']))
              for t in truths if t['score_causes']}
    id_hash = hashlib.sha256('\n'.join(sorted(ids)).encode()).hexdigest()
    metrics, diagnosis_rows, cause_rows = {}, [], []
    for method, by_id in predictions.items():
        if set(by_id) != expected:
            raise ValueError(f'Prediction ID coverage differs for {method}')
        scored_rows = [{'run_id': rid, 'diagnosed_primary': (pred['causes'][0] if pred['causes'] else 'unknown'),
                        'diagnosed_causes': '|'.join(pred['causes']), 'state': pred['state']}
                       for rid, pred in by_id.items()]
        result = evaluate([row for row in scored_rows if row['run_id'] in scored], scored)
        correct_state = sum(by_id[t['run_id']]['state'] == t['expected_state'] for t in truths)
        result['state_accuracy'] = {'correct': correct_state, 'total': len(truths),
                                    'accuracy': correct_state / len(truths)}
        strata = {}
        for treatment in ('provided', 'withheld'):
            subset = {t['run_id']: scored[t['run_id']] for t in truths
                      if t['score_causes'] and t['message_treatment'] == treatment}
            strata[treatment] = evaluate([r for r in scored_rows if r['run_id'] in subset], subset)['total']
        result['message_strata'] = strata
        metrics[method] = result
        write_csv(args.output / f'{method}.csv', scored_rows,
                  ['run_id', 'diagnosed_primary', 'diagnosed_causes', 'state'])
        exact = result['total']['exact_correct']
        interval = wilson(exact, result['total']['runs'])
        diagnosis_rows.append({
            'method': method, 'matched_input_set_sha256': id_hash,
            'cause_cases': result['total']['runs'], 'exact_matches': exact,
            'exact_set_accuracy': result['total']['exact_accuracy'],
            'exact_95ci_lower': interval['lower'], 'exact_95ci_upper': interval['upper'],
            'micro_precision': result['multilabel']['micro']['precision'],
            'micro_recall': result['multilabel']['micro']['recall'],
            'micro_f1': result['multilabel']['micro']['f1'],
            'state_accuracy': correct_state / len(truths), 'state_cases': len(truths),
        })
        for treatment, group in strata.items():
            cause_rows.append({'method': method, 'message_treatment': treatment,
                               'cases': group['runs'], 'exact_matches': group['exact_correct'],
                               'exact_set_accuracy': group['exact_accuracy']})

    eligible = [t['run_id'] for t in truths if t['recovery_eligible']]
    eligible_set_hash = hashlib.sha256('\n'.join(sorted(eligible)).encode()).hexdigest()
    recovery_rows, family_rows = [], []
    statuses = ('modeled_feasible', 'modeled_infeasible', 'refused', 'budget_exhausted')
    for method, by_id in repairs.items():
        counts = {status: sum(by_id[rid]['status'] == status for rid in eligible) for status in statuses}
        recovery_rows.append({'method': method, 'matched_input_set_sha256': eligible_set_hash,
                              'blocked_cases': len(eligible), **counts,
                              'modeled_feasibility_rate': counts['modeled_feasible'] / len(eligible)})
        for family in sorted({t['family'] for t in truths if t['run_id'] in eligible}):
            subset = [t['run_id'] for t in truths if t['run_id'] in eligible and t['family'] == family]
            family_rows.append({'method': method, 'family': family, 'cases': len(subset),
                                **{status: sum(by_id[rid]['status'] == status for rid in subset)
                                   for status in statuses}})

    report = {
        'evaluation_kind': 'held-out synthetic snapshot benchmark v4',
        'generated_after_source_freeze': frozen['frozen_at'],
        'case_count': len(truths), 'cause_scored_cases': len(scored),
        'state_scored_cases': len(truths), 'recovery_eligible_cases': len(eligible),
        'matched_diagnosis_input_set_sha256': id_hash,
        'matched_recovery_input_set_sha256': eligible_set_hash,
        'diagnosis': metrics, 'diagnosis_comparison': diagnosis_rows,
        'message_availability_comparison': cause_rows,
        'recovery_comparison': recovery_rows, 'recovery_by_family': family_rows,
        'dataset_manifest_sha256': sha(folder / 'manifest.json'),
        'frozen_source_sha256': frozen['source_sha256'],
        'evaluator_sha256': sha(__file__),
        'interpretation': [
            'Diagnosis rows are matched: every method predicts all IDs from the same frozen snapshot set.',
            'Cause accuracy uses only supported cause-labeled cases; all cases remain in state scoring.',
            'Recovery feasibility is an offline counterfactual model, not measured live repair success.',
            'The data are synthetic and project-authored; results are not production accuracy claims.',
            'Wilson 95% intervals describe binomial sampling uncertainty only; they do not capture generator or domain shift.',
        ],
    }
    (args.output / 'metrics.json').write_text(json.dumps(report, indent=2) + '\n')
    (args.output / 'recovery_predictions.json').write_text(json.dumps(repairs, indent=2) + '\n')
    write_csv(args.output / 'diagnosis_summary.csv', diagnosis_rows, list(diagnosis_rows[0]))
    write_csv(args.output / 'message_availability.csv', cause_rows, list(cause_rows[0]))
    write_csv(args.output / 'recovery_summary.csv', recovery_rows, list(recovery_rows[0]))
    write_csv(args.output / 'recovery_by_family.csv', family_rows, list(family_rows[0]))
    print(json.dumps({'diagnosis': diagnosis_rows, 'recovery': recovery_rows}, indent=2))
    print('Saved:', args.output)


if __name__ == '__main__':
    main()
