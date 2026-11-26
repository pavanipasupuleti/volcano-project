#!/usr/bin/env python3
"""Pre-run design check for Dataset v2. Needs no cluster. Exits non-zero on any problem."""
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

V2 = Path("data/v2")
V2_SCENARIOS = Path("scenarios/v2")
SNAP = Path("data/processed/node_capacity_snapshot.json")
CLASSES = ["healthy", "insufficient_cpu", "insufficient_memory", "exceeds_cluster_capacity",
           "node_selector_mismatch", "untolerated_taint", "gang_min_available", "mixed_cause"]
ALL = ["insufficient_cpu", "insufficient_memory", "exceeds_cluster_capacity",
       "node_selector_mismatch", "untolerated_taint", "gang_min_available"]
RUNS_PER_CLASS = 15
MAX_CPU_M = 28000


def cpu_m(s):
    s = str(s)
    return int(s[:-1]) if s.endswith("m") else int(float(s) * 1000)


def gi(s):
    s = str(s)
    if s.endswith("Ki"):
        return int(s[:-2]) / 1024 ** 2
    if s.endswith("Mi"):
        return int(s[:-2]) / 1024
    if s.endswith("Gi"):
        return int(s[:-2])
    return int(s) / 1024 ** 3


snap = json.load(SNAP.open())
nodes = [dict(name=n["metadata"]["name"], cpu=cpu_m(n["status"]["allocatable"]["cpu"]),
              mem=gi(n["status"]["allocatable"]["memory"]),
              labels=n["metadata"].get("labels", {})) for n in snap["items"]]
kwok = [n for n in nodes if n["labels"].get("type") == "kwok"]
total_mem = sum(n["mem"] for n in nodes)
max_cpu = max(n["cpu"] for n in kwok)
max_mem = max(n["mem"] for n in kwok)

rows = []
for r in csv.DictReader((V2 / "v2_truth.csv").open()):
    rows.append(dict(name=r["scenario"], cls=r["class"],
                     causes=[c for c in (r["cause_1"], r["cause_2"]) if c],
                     pods=int(r["pods"]), cpu=cpu_m(r["cpu"]),
                     mem=float(r["memory_gib"]) if r["memory_gib"] else None,
                     sel=r["selector"], taint=r["taint"]))


def fits(r):
    return sum(n["cpu"] // r["cpu"] for n in kwok)


def sel_absent(sel):
    k, v = sel.split("=", 1)
    return not any(n["labels"].get(k) == v for n in nodes)


def cause_holds(c, r):
    if c == "insufficient_cpu":
        return r["cpu"] > max_cpu and r["pods"] * r["cpu"] <= MAX_CPU_M
    if c == "insufficient_memory":
        return r["mem"] is not None and max_mem < r["mem"] <= total_mem
    if c == "exceeds_cluster_capacity":
        return r["mem"] is not None and r["mem"] > total_mem
    if c == "node_selector_mismatch":
        return bool(r["sel"]) and sel_absent(r["sel"])
    if c == "untolerated_taint":
        return bool(r["taint"]) and r["taint"].split("=")[0] != "kwok.x-k8s.io/node"
    if c == "gang_min_available":
        return r["pods"] > 1 and r["pods"] > fits(r) and r["pods"] * r["cpu"] <= MAX_CPU_M
    return False


problems = []
for r in rows:
    if not (V2_SCENARIOS / f"{r['name']}.yaml").is_file():
        problems.append(f"{r['name']}: manifest file missing")
    for c in ALL:
        ok = cause_holds(c, r)
        if c in r["causes"] and not ok:
            problems.append(f"{r['name']}: injected cause {c} does not hold")
        if c not in r["causes"] and ok:
            problems.append(f"{r['name']}: extra cause {c} also holds")
    if not r["causes"] and not (fits(r) >= r["pods"] and r["mem"] is None and not r["sel"] and not r["taint"]):
        problems.append(f"{r['name']}: healthy scenario would not fit or carries a fault")
    if r["pods"] * r["cpu"] > MAX_CPU_M:
        problems.append(f"{r['name']}: total CPU above {MAX_CPU_M // 1000}")

by_cls = defaultdict(list)
for r in rows:
    by_cls[r["cls"]].append(r)
for c in CLASSES:
    if c not in by_cls:
        problems.append(f"class {c} missing")

known = {r["name"]: r["cls"] for r in rows}
plan = list(csv.DictReader((V2 / "v2_plan.csv").open()))
ids = Counter(p["run_id"] for p in plan)
for rid, n in ids.items():
    if n > 1:
        problems.append(f"duplicate run_id {rid}")
runs = Counter()
for p in plan:
    if p["scenario"] not in known:
        problems.append(f"plan uses unknown scenario {p['scenario']}")
    else:
        runs[known[p["scenario"]]] += 1

print(f"cluster snapshot: total memory {total_mem:.3f} GiB, KWOK node max {max_cpu / 1000:g} CPU / {max_mem:g} GiB\n")
print(f"{'class':<26}{'settings':>9}{'runs':>6}")
for c in CLASSES:
    items = by_cls.get(c, [])
    variety = len({(r["pods"], r["cpu"], r["mem"], r["sel"], r["taint"]) for r in items})
    print(f"{c:<26}{variety:>9}{runs[c]:>6}")
    if variety < 3:
        problems.append(f"class {c}: only {variety} distinct settings (need 3)")
    if runs[c] != RUNS_PER_CLASS:
        problems.append(f"class {c}: {runs[c]} planned runs (need {RUNS_PER_CLASS})")

print("\nMessage patterns are reported after the v2 run, per class, with no pass/fail.")
if problems:
    print(f"\nGATE FAILED: {len(problems)} problem(s)")
    for p in problems:
        print("  -", p)
    sys.exit(1)
print("\nGATE PASSED")
