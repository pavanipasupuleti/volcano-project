#!/usr/bin/env python3
"""Strict evaluation of diagnosis CSVs against separately supplied ground truth."""
import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

CAUSES = {'healthy', 'insufficient_cpu', 'insufficient_memory',
          'exceeds_cluster_capacity', 'node_selector_mismatch',
          'untolerated_taint', 'gang_min_available'}
CLASSES = CAUSES | {'mixed_cause'}
PREDICTIONS = CAUSES | {'unknown', 'error'}


def read_rows(path, required):
    with open(path, newline='') as file:
        reader = csv.DictReader(file)
        fields = reader.fieldnames or []
        if len(fields) != len(set(fields)) or not set(required) <= set(fields):
            raise ValueError(f'{path}: missing or duplicate columns')
        rows = list(reader)
    if not rows:
        raise ValueError(f'{path}: empty input')
    for row in rows:
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f'{path}: malformed CSV row')
        if any(row.get(k, '').strip() for k in ('run_error', 'cleanup_error')):
            raise ValueError(f'{path}: failed run must be resolved before scoring')
        if 'scheduled' in row and row['scheduled'] not in ('True', 'False', 'true', 'false'):
            raise ValueError(f'{path}: invalid scheduled value')
    return rows


def unique(rows, key):
    result = {}
    for row in rows:
        value = row.get(key, '')
        if not value or value != value.strip() or value in result:
            raise ValueError(f'Empty, whitespace-padded or duplicate {key}: {value!r}')
        result[value] = row
    if not result:
        raise ValueError('Empty input')
    return result


def truth_rows(rows, scenarios=None):
    result = {}
    for rid, row in unique(rows, 'run_id').items():
        if row.get('run_error') or row.get('cleanup_error'):
            raise ValueError(f'Failed truth run: {rid}')
        if scenarios is None:
            cls = row['injected_cause']
            causes = {cls}
        else:
            if row['scenario'] not in scenarios:
                raise ValueError(f'Unknown scenario: {row["scenario"]}')
            scenario = scenarios[row['scenario']]
            cls = scenario['class']
            causes = {scenario[k] for k in ('cause_1', 'cause_2') if scenario[k]} or {'healthy'}
        if cls not in CLASSES or not causes <= CAUSES:
            raise ValueError(f'Invalid truth labels: {rid}')
        if (cls == 'mixed_cause' and (len(causes) < 2 or 'healthy' in causes)) or (
                cls != 'mixed_cause' and causes != {cls}):
            raise ValueError(f'Inconsistent truth class/causes: {rid}')
        result[rid] = (cls, causes)
    return result


def prf(tp, fp, fn):
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return dict(precision=precision, recall=recall,
                f1=2 * precision * recall / (precision + recall) if precision + recall else 0.0,
                tp=tp, fp=fp, fn=fn)


def evaluate(predictions, truth):
    predictions = unique(predictions, 'run_id')
    if not truth:
        raise ValueError('Empty truth')
    if predictions.keys() != truth.keys():
        raise ValueError(f'ID coverage mismatch: missing={sorted(truth.keys()-predictions.keys())}; '
                         f'extra={sorted(predictions.keys()-truth.keys())}')
    counts = defaultdict(Counter)
    confusion = defaultdict(Counter)
    labels = {c for _, causes in truth.values() for c in causes}
    pairs = []
    for rid, (cls, expected) in truth.items():
        row = predictions[rid]
        primary = row.get('diagnosed_primary', '')
        raw = row.get('diagnosed_causes', '')
        tokens = raw.split('|') if raw else []
        named = set(tokens) if tokens else {primary}
        if primary not in PREDICTIONS or not named <= PREDICTIONS or len(tokens) != len(set(tokens)):
            raise ValueError(f'Invalid prediction labels: {rid}')
        if primary not in named or (len(named) > 1 and named & {'healthy', 'unknown', 'error'}):
            raise ValueError(f'Inconsistent primary/causes: {rid}')
        if row.get('run_error') or row.get('cleanup_error'):
            raise ValueError(f'Failed prediction run: {rid}')
        counts[cls].update(runs=1, any_correct=bool(expected & named),
                           all_correct=expected <= named, exact_correct=expected == named,
                           primary_correct=primary in expected)
        confusion[cls][primary] += 1
        pairs.append((expected, named))
        labels.update(named - {'unknown', 'error'})
    # Unknown/error are abstentions: no positive cause, but all missed truth labels count as FN.
    metrics = {label: prf(sum(label in t and label in p for t, p in pairs),
                          sum(label not in t and label in p for t, p in pairs),
                          sum(label in t and label not in p for t, p in pairs))
               for label in sorted(labels)}
    total = Counter()
    for value in counts.values():
        total.update(value)
    for key in ('any', 'all', 'exact', 'primary'):
        total[key + '_accuracy'] = total[key + '_correct'] / total['runs']
    micro = prf(*(sum(v[k] for v in metrics.values()) for k in ('tp', 'fp', 'fn')))
    macro = {k: sum(v[k] for v in metrics.values()) / len(metrics) for k in ('precision', 'recall', 'f1')}
    return dict(total=dict(total), per_class=dict(counts), confusion=dict(confusion),
                multilabel=dict(per_label=metrics, micro=micro, macro=macro,
                                convention='Healthy is a label; unknown/error are abstentions; undefined ratios are zero.'))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--diag', required=True)
    parser.add_argument('--truth')
    parser.add_argument('--v2-runs')
    parser.add_argument('--v2-truth')
    parser.add_argument('--json-output', type=Path)
    args = parser.parse_args(argv)
    if bool(args.truth) == bool(args.v2_runs or args.v2_truth) or (not args.truth and not (args.v2_runs and args.v2_truth)):
        parser.error('Use --truth OR both --v2-runs and --v2-truth')
    try:
        predictions = read_rows(args.diag, ['run_id', 'diagnosed_primary', 'diagnosed_causes'])
        if args.truth:
            truth = truth_rows(read_rows(args.truth, ['run_id', 'injected_cause']))
        else:
            scenarios = unique(read_rows(args.v2_truth, ['scenario', 'class', 'cause_1', 'cause_2']), 'scenario')
            truth = truth_rows(read_rows(args.v2_runs, ['run_id', 'scenario']), scenarios)
        report = evaluate(predictions, truth)
        if args.json_output:
            with args.json_output.open('x') as file:
                json.dump(report, file, indent=2)
                file.write('\n')
    except (ValueError, OSError, KeyError) as error:
        print(f'Refusing to score: {error}', file=sys.stderr)
        return 1
    print(f'{"class":<28}{"runs":>6}{"any-correct":>14}{"all-correct":>14}{"exact-set":>14}')
    for cls, values in list(sorted(report['per_class'].items())) + [('TOTAL', report['total'])]:
        n = values['runs']
        print(f'{cls:<28}{n:>6}' + ''.join(f'{values[k]/n:>14.2%}' for k in ('any_correct', 'all_correct', 'exact_correct')))
    print('\nMultilabel metrics:', json.dumps(report['multilabel'], indent=2))
    print('\nPrimary confusion:', json.dumps(report['confusion'], indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
