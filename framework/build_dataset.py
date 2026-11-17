#!/usr/bin/env python3
"""Build a structured dataset/ folder from the existing result files. Re-runs nothing, changes no source file.
  python3 framework/build_dataset.py            # writes dataset/ (refuses if dataset/ is not empty)
  python3 framework/build_dataset.py --out /tmp/ds_try
Inputs (all optional except v1 runs and v2 runs):
  data/processed/runs.csv, data/processed/v1_truth.csv     (Dataset 1, development set, Volcano)
  data/v2/v2_runs.csv, data/v2/v2_truth.csv                (Dataset 2, test set, Volcano)
  data/v2/default_runs.csv                                 (Dataset 2 scenarios on the default scheduler)
Outputs: runs.csv, messages.csv, labels.csv, scenarios.csv, README.md, DATA_DICTIONARY.md, SOURCES.txt"""
import argparse
import csv
import hashlib
import re
import sys
from datetime import date
from pathlib import Path

CLASSES = ["healthy", "insufficient_cpu", "insufficient_memory", "exceeds_cluster_capacity",
           "node_selector_mismatch", "untolerated_taint", "gang_min_available", "mixed_cause"]
AUDIT = {"v2-healthy-4pod-2cpu": "infeasible on this cluster (3.9 CPU free per node); see docs/v2_label_audit.md"}

SRC = dict(v1_runs="data/processed/runs.csv", v1_truth="data/processed/v1_truth.csv",
           v2_runs="data/v2/v2_runs.csv", v2_truth="data/v2/v2_truth.csv",
           default_runs="data/v2/default_runs.csv")


def read(p):
    with open(p, newline="") as f:
        return list(csv.DictReader(f))


def clean(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def boolean(s):
    s = (s or "").strip().lower()
    return "true" if s == "true" else "false" if s == "false" else ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="dataset")
    a = ap.parse_args()
    out = Path(a.out)
    if out.exists() and any(out.iterdir()):
        sys.exit(f"{out}/ is not empty. Refusing to overwrite. Use --out another_folder.")
    for k in ("v1_runs", "v1_truth", "v2_runs", "v2_truth"):
        if not Path(SRC[k]).is_file():
            sys.exit(f"missing input: {SRC[k]}")

    v1_truth = {r["run_id"]: r["injected_cause"] for r in read(SRC["v1_truth"])}
    v2_truth = {r["scenario"]: r for r in read(SRC["v2_truth"])}

    runs, msgs, labels, problems = [], [], [], []

    def add(dataset, split, default_scheduler, rows, label_for):
        for r in rows:
            rid = clean(r.get("run_id"))
            lab = label_for(r)
            if not rid:
                problems.append(f"{dataset}: row without run_id")
                continue
            if lab is None:
                problems.append(f"{dataset}: no label for {rid}")
                continue
            runs.append(dict(dataset=dataset, split=split, run_id=rid,
                             scheduler=(clean(r.get("scheduler")) or ("default" if default_scheduler else "volcano")),
                             scenario=clean(r.get("scenario")), time_utc=clean(r.get("time_utc")),
                             scheduled=boolean(r.get("scheduled")), pod_states=clean(r.get("pod_states")),
                             podgroup_phase=clean(r.get("podgroup_phase")), run_error=clean(r.get("run_error")),
                             audit_note=AUDIT.get(clean(r.get("scenario")), "")))
            msgs.append(dict(dataset=dataset, run_id=rid, podgroup_message=clean(r.get("podgroup_message")),
                             pod_event_message=clean(r.get("pod_event_message"))))
            labels.append(dict(dataset=dataset, run_id=rid, **lab))

    def v1_label(r):
        c = v1_truth.get(r.get("run_id"))
        return None if c is None else dict(true_class=c, cause_1="" if c == "healthy" else c, cause_2="", n_causes=0 if c == "healthy" else 1)

    def v2_label(r):
        s = v2_truth.get(clean(r.get("scenario")))
        if not s:
            return None
        causes = [c for c in (s["cause_1"], s["cause_2"]) if c]
        return dict(true_class=s["class"], cause_1=s["cause_1"], cause_2=s["cause_2"], n_causes=len(causes))

    add("v1", "development", False, read(SRC["v1_runs"]), v1_label)
    add("v2", "test", False, read(SRC["v2_runs"]), v2_label)
    if Path(SRC["default_runs"]).is_file():
        add("v2_default", "comparison", True, read(SRC["default_runs"]), v2_label)

    keys = [(r["dataset"], r["run_id"]) for r in runs]
    if len(keys) != len(set(keys)):
        problems.append("duplicate (dataset, run_id) pairs")
    for r in labels:
        if r["dataset"] != "v1" and r["true_class"] not in CLASSES:
            problems.append(f"unknown class {r['true_class']} in {r['run_id']}")
    if problems:
        print("PROBLEMS:")
        for p in problems[:30]:
            print("  -", p)
        sys.exit("Nothing written.")

    scen_fields = ["scenario", "class", "cause_1", "cause_2", "pods", "cpu", "memory_gib", "selector", "taint",
                   "expected_recovery_draft"]
    scenarios = [{k: s.get(k, "") for k in scen_fields} for s in v2_truth.values()]

    out.mkdir(parents=True, exist_ok=True)

    def write(name, rows, fields):
        with open(out / name, "w", newline="") as f:
            w = csv.DictWriter(f, fields)
            w.writeheader()
            w.writerows(rows)

    write("runs.csv", runs, list(runs[0].keys()))
    write("messages.csv", msgs, ["dataset", "run_id", "podgroup_message", "pod_event_message"])
    write("labels.csv", labels, ["dataset", "run_id", "true_class", "cause_1", "cause_2", "n_causes"])
    write("scenarios.csv", scenarios, scen_fields)

    n = {d: sum(1 for r in runs if r["dataset"] == d) for d in ("v1", "v2", "v2_default")}
    (out / "SOURCES.txt").write_text("".join(f"{SRC[k]}  sha256={sha(SRC[k])}\n" for k in SRC if Path(SRC[k]).is_file()))
    (out / "DATA_DICTIONARY.md").write_text(DICT)
    (out / "README.md").write_text(README.format(today=date.today().isoformat(), **n))
    print(f"wrote {out}/  runs: v1={n['v1']}  v2={n['v2']}  v2_default={n['v2_default']}  scenarios={len(scenarios)}")
    print("checks passed: every run has a label, no duplicate ids, v2 classes are valid")


DICT = """# Data dictionary

Join key between runs.csv, messages.csv and labels.csv: (`dataset`, `run_id`).
The answer key (labels.csv) is kept separate on purpose. A diagnoser must never read it.
Evidence a diagnoser may read: `scheduled`, `pod_states`, `podgroup_phase`, `run_error` (runs.csv) and `podgroup_message`, `pod_event_message` (messages.csv).

## runs.csv (one row per run)
| column | type | meaning |
|---|---|---|
| dataset | text | `v1` development set, `v2` test set, `v2_default` Dataset-2 scenarios on the default scheduler |
| split | text | `development`, `test`, or `comparison` |
| run_id | text | unique id of the run inside its dataset |
| scheduler | text | `volcano` or `default` |
| scenario | text | scenario name (Dataset 2 scenarios are described in scenarios.csv) |
| time_utc | timestamp | when the run was recorded |
| scheduled | true/false | whether all pods were bound to nodes |
| pod_states | text | pod phases seen, joined with `|` |
| podgroup_phase | text | Volcano PodGroup phase (empty for the default scheduler) |
| run_error | text | non-empty if the run itself failed (infrastructure error) |
| audit_note | text | set when a scenario was later found to be infeasible; see docs/v2_label_audit.md |

## messages.csv (scheduler messages; part of the evidence a diagnoser may read)
| column | meaning |
|---|---|
| dataset, run_id | join key |
| podgroup_message | message on the Volcano PodGroup, whitespace cleaned |
| pod_event_message | scheduler event or PodScheduled condition message, whitespace cleaned |

## labels.csv (the answer key)
| column | meaning |
|---|---|
| dataset, run_id | join key |
| true_class | one of: healthy, insufficient_cpu, insufficient_memory, exceeds_cluster_capacity, node_selector_mismatch, untolerated_taint, gang_min_available, mixed_cause. v1 classes are copied from v1_truth.csv as recorded. |
| cause_1, cause_2 | injected cause(s); cause_2 is only set for mixed_cause |
| n_causes | number of injected causes (0 for healthy) |

## scenarios.csv (Dataset 2 scenario settings)
| column | meaning |
|---|---|
| scenario | scenario name |
| class, cause_1, cause_2 | injected class and causes |
| pods, cpu, memory_gib | number of pods and resources requested per pod |
| selector, taint | node selector and taint used by the scenario, if any |
| expected_recovery_draft | DRAFT recovery idea, not validated; do not use as ground truth |
"""

README = """# Dataset: scheduling failures in Volcano and Kubernetes (generated {today})

Built by framework/build_dataset.py from the raw result files. No run was repeated and no source file was changed.
SOURCES.txt lists each source file with its SHA-256.

| dataset | split | runs |
|---|---|---|
| v1 | development | {v1} |
| v2 | test | {v2} |
| v2_default | comparison | {v2_default} |

Files: runs.csv, messages.csv, labels.csv, scenarios.csv, DATA_DICTIONARY.md.
Known limits: the 4-pod healthy scenario in v2 is flagged in audit_note (infeasible on this cluster).
Raw evidence (JSON from kubectl) stays in data/v2/raw and data/v2/default_raw.
Licence: add one before sharing outside the project.
"""

if __name__ == "__main__":
    main()
