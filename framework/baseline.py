#!/usr/bin/env python3
"""Baseline detector: first match on the message text only.
Inputs allowed: scheduled, pod_states, podgroup_phase, podgroup_message, pod_event_message.
The answer key (injected_cause) is used ONLY for scoring."""
import csv, collections, re

rows = list(csv.DictReader(open("data/processed/runs.csv")))

def baseline(r):
    if r["scheduled"] == "True":
        return "healthy"
    msg = (r["pod_event_message"] or r["podgroup_message"] or "")
    reason = msg.split("Origin reason is")[-1]
    if "Insufficient cpu" in reason:
        return "insufficient_cpu"
    if "Insufficient memory" in reason:
        return "insufficient_memory"
    if "untolerated taint" in reason:
        return "untolerated_taint"
    if "didn't match Pod's node affinity/selector" in reason:
        return "node_selector_mismatch"
    return "unknown"

classes = ["healthy", "insufficient_cpu", "insufficient_memory", "exceeds_cluster_capacity",
           "node_selector_mismatch", "untolerated_taint", "gang_min_available"]
labels = classes + ["unknown"]
conf = collections.defaultdict(collections.Counter)
for r in rows:
    conf[r["injected_cause"]][baseline(r)] += 1

total = len(rows)
correct = sum(conf[c][c] for c in classes)
print(f"Rows: {total}   Accuracy: {correct}/{total} = {correct/total:.3f}\n")

print(f"{'class':<26}{'precision':>10}{'recall':>8}{'f1':>7}")
for c in classes:
    tp = conf[c][c]
    fp = sum(conf[o][c] for o in classes if o != c)
    fn = sum(v for k, v in conf[c].items() if k != c)
    p = tp / (tp + fp) if tp + fp else 0.0
    rc = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * rc / (p + rc) if p + rc else 0.0
    print(f"{c:<26}{p:>10.2f}{rc:>8.2f}{f1:>7.2f}")

print("\nConfusion matrix (rows = true cause, columns = guess):")
print(f"{'':<26}" + "".join(f"{l[:11]:>12}" for l in labels))
for c in classes:
    print(f"{c:<26}" + "".join(f"{conf[c][l]:>12}" for l in labels))

with open("results/baseline_confusion.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["true"] + labels)
    for c in classes:
        w.writerow([c] + [conf[c][l] for l in labels])
print("\nSaved results/baseline_confusion.csv")
