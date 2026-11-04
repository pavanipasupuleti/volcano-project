#!/usr/bin/env python3
"""Score diagnoser output against the answer key. The key is read ONLY here.
v1:  python framework/score_diagnoser.py --diag results/v1_diag.csv --truth data/processed/v1_truth.csv
v2:  python framework/score_diagnoser.py --diag results/v2_diag.csv --v2-runs data/v2/v2_runs.csv --v2-truth data/v2/v2_truth.csv
Mixed v2 cases count as correct if the diagnosis names ANY injected cause (and, shown separately, ALL)."""
import argparse
import csv
from collections import Counter, defaultdict

ap = argparse.ArgumentParser()
ap.add_argument("--diag", required=True)
ap.add_argument("--truth")
ap.add_argument("--v2-runs")
ap.add_argument("--v2-truth")
a = ap.parse_args()

diag = {r["run_id"]: r for r in csv.DictReader(open(a.diag))}
truth = {}  # run_id -> (class, set of causes)
if a.truth:
    for r in csv.DictReader(open(a.truth)):
        truth[r["run_id"]] = (r["injected_cause"], {r["injected_cause"]})
else:
    t = {r["scenario"]: r for r in csv.DictReader(open(a.v2_truth))}
    for r in csv.DictReader(open(a.v2_runs)):
        s = t[r["scenario"]]
        causes = {c for c in (s["cause_1"], s["cause_2"]) if c} or {"healthy"}
        truth[r["run_id"]] = (s["class"], causes)

conf = defaultdict(Counter)
any_ok, all_ok, n = Counter(), Counter(), Counter()
for rid, (cls, causes) in truth.items():
    if rid not in diag:
        continue
    d = diag[rid]
    named = set(filter(None, d["diagnosed_causes"].split("|"))) or {d["diagnosed_primary"]}
    conf[cls][d["diagnosed_primary"]] += 1
    n[cls] += 1
    any_ok[cls] += bool(causes & ({d["diagnosed_primary"]} | named))
    all_ok[cls] += causes <= named or causes <= {d["diagnosed_primary"]}

print(f"{'class':<26}{'runs':>5}{'any-correct':>13}{'all-correct':>13}")
for c in sorted(n):
    print(f"{c:<26}{n[c]:>5}{any_ok[c]/n[c]:>13.0%}{all_ok[c]/n[c]:>13.0%}")
tot = sum(n.values())
print(f"{'TOTAL':<26}{tot:>5}{sum(any_ok.values())/tot:>13.0%}{sum(all_ok.values())/tot:>13.0%}")
print("\nConfusion (rows = truth class, columns = diagnosed primary):")
cols = sorted({k for c in conf.values() for k in c})
print(f"{'':<26}" + "".join(f"{k[:14]:>16}" for k in cols))
for c in sorted(conf):
    print(f"{c:<26}" + "".join(f"{conf[c][k]:>16}" for k in cols))
print("\nPer-class precision / recall (on primary, single-cause classes only):")
for c in sorted(conf):
    tp = conf[c][c]
    fp = sum(conf[o][c] for o in conf if o != c)
    fn = sum(conf[c].values()) - tp
    p = tp / (tp + fp) if tp + fp else float("nan")
    r = tp / (tp + fn) if tp + fn else float("nan")
    print(f"  {c:<26} precision {p:.2f}  recall {r:.2f}")
