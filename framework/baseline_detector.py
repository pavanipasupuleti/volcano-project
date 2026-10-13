#!/usr/bin/env python3
"""Baseline detector: guess the cause from the scheduler message text only.

The detector may use only these columns: scheduled, pod_states,
podgroup_phase, podgroup_message, pod_event_message. The column
`injected_cause` is the answer key and is used ONLY for scoring.

Example:
    python3 framework/baseline_detector.py
"""

import argparse
import collections
import csv
import sys
from pathlib import Path
from typing import Dict, List, Optional

import config

UNKNOWN = "unknown"

# (text found in the scheduler's reason, predicted cause) - first match wins.
MESSAGE_RULES = [
    ("Insufficient cpu", "insufficient_cpu"),
    ("Insufficient memory", "insufficient_memory"),
    ("untolerated taint", "untolerated_taint"),
    ("didn't match Pod's node affinity/selector", "node_selector_mismatch"),
]
HEALTHY = "healthy"
REASON_MARKER = "Origin reason is"


def predict(row: Dict[str, str]) -> str:
    """Predict the cause of one run from its message text."""
    if row["scheduled"] == "True":
        return HEALTHY
    message = row["pod_event_message"] or row["podgroup_message"] or ""
    reason = message.split(REASON_MARKER)[-1]
    for text, cause in MESSAGE_RULES:
        if text in reason:
            return cause
    return UNKNOWN


def score(rows: List[Dict[str, str]]):
    """Return confusion[true][predicted] counts."""
    confusion = collections.defaultdict(collections.Counter)
    for row in rows:
        confusion[row["injected_cause"]][predict(row)] += 1
    return confusion


def per_class_metrics(confusion, classes: List[str]) -> Dict[str, Dict[str, float]]:
    metrics = {}
    for cls in classes:
        tp = confusion[cls][cls]
        fp = sum(confusion[other][cls] for other in classes if other != cls)
        fn = sum(n for guess, n in confusion[cls].items() if guess != cls)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = (2 * precision * recall / (precision + recall)
              if precision + recall else 0.0)
        metrics[cls] = {"precision": precision, "recall": recall, "f1": f1}
    return metrics


def write_confusion_csv(path: Path, confusion, classes: List[str]) -> None:
    labels = classes + [UNKNOWN]
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["true"] + labels)
        for cls in classes:
            writer.writerow([cls] + [confusion[cls][label] for label in labels])


def print_report(confusion, classes: List[str], total: int) -> None:
    correct = sum(confusion[c][c] for c in classes)
    print(f"Rows: {total}   Accuracy: {correct}/{total} = {correct / total:.3f}\n")

    print(f"{'class':<26}{'precision':>10}{'recall':>8}{'f1':>7}")
    for cls, m in per_class_metrics(confusion, classes).items():
        print(f"{cls:<26}{m['precision']:>10.2f}{m['recall']:>8.2f}{m['f1']:>7.2f}")

    labels = classes + [UNKNOWN]
    print("\nConfusion matrix (rows = true cause, columns = guess):")
    print(f"{'':<26}" + "".join(f"{label[:11]:>12}" for label in labels))
    for cls in classes:
        print(f"{cls:<26}" + "".join(f"{confusion[cls][l]:>12}" for l in labels))


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--input", type=Path, default=config.RUNS_CSV,
                        help="Dataset CSV (default: %(default)s)")
    parser.add_argument("--output", type=Path, default=config.BASELINE_CONFUSION_CSV,
                        help="Confusion matrix CSV (default: %(default)s)")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    with open(args.input, newline="") as file:
        rows = list(csv.DictReader(file))
    if not rows:
        print(f"No rows in {args.input}", file=sys.stderr)
        return 1

    # Classes come from the scenario catalog so there is one source of truth.
    classes = [scenario.injected_cause for scenario in config.load_catalog()]
    invalid = [row for row in rows
               if row.get("run_error") or row.get("cleanup_error")
               or row.get("injected_cause") not in classes
               or row.get("scheduled") not in {"True", "False"}]
    if invalid:
        print(f"Refusing to score {len(invalid)} invalid or failed runs.", file=sys.stderr)
        return 1
    confusion = score(rows)
    print_report(confusion, classes, len(rows))
    write_confusion_csv(args.output, confusion, classes)
    print(f"\nSaved {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
