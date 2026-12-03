#!/usr/bin/env python3
"""Run the non-gang v2 scenarios through the DEFAULT Kubernetes scheduler (plain Pods, no schedulerName).
Same resources / nodeSelector / tolerations / taint scripts as the Volcano runs. Never touches runs.csv or v2_runs.csv.
  python src/run_default.py --dry-run --limit 1                       # print the Pod YAML only
  python src/run_default.py --limit 2 --output-csv /tmp/d.csv         # trial
  python src/run_default.py                                           # full set (3 runs per scenario)
Safe to stop and restart: finished run_ids are skipped."""
import argparse
from experiment_session import current, launch
import csv
import json
import random
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml
from runner_history import completed_run_ids

V2 = Path("data/v2")
V2_SCENARIOS = Path("scenarios/v2")
SCEN = V2_SCENARIOS
SKIP_CLASSES = {"gang_min_available"}          # the default scheduler has no gang scheduling
SKIP_SCENARIOS = {"v2-healthy-4pod-2cpu"}      # infeasible on this cluster (see docs/audits/v2_label_audit.md)
FIELDS = ["run_id", "time_utc", "scheduler", "scenario", "injected_cause", "scheduled", "pod_states",
          "podgroup_phase", "podgroup_message", "pod_event_message", "run_error", "cleanup_error"]


def kubectl(*args, stdin=None, timeout=60):
    session = current()
    if args[0] == "create":
        for manifest in json.loads(stdin)["items"]:
            session.create(manifest)
        return ""
    if args[0] == "delete":
        session.cleanup_resources()
        return ""
    return session.command(*args, stdin=stdin, timeout=timeout)


def pods_for(scenario_name, run_id):
    with open(SCEN / f"{scenario_name}.yaml") as manifest_file:
        job = yaml.safe_load(manifest_file)
    task = job["spec"]["tasks"][0]
    pods = []
    for i in range(task["replicas"]):
        spec = dict(task["template"]["spec"])
        spec["restartPolicy"] = "Never"          # no schedulerName -> default-scheduler
        pods.append({"apiVersion": "v1", "kind": "Pod",
                     "metadata": {"name": f"{scenario_name}-{run_id.rsplit('-', 1)[-1]}-{i}", "labels": {"run": run_id}},
                     "spec": spec})
    return pods


def run_script(name):
    if name:
        current().fault_script(SCEN / name)


def observe(run_id, wait):
    """Poll until all pods are bound, or at least one has a FailedScheduling condition for 10 s, or timeout."""
    start, seen_fail = time.time(), None
    while True:
        items = json.loads(kubectl("get", "pods", "-l", f"run={run_id}", "-o", "json"))["items"]
        bound = [p for p in items if p["spec"].get("nodeName")]
        if items and len(bound) == len(items):
            return items
        failed = [p for p in items for c in p["status"].get("conditions", [])
                  if c["type"] == "PodScheduled" and c["status"] == "False"]
        if failed and seen_fail is None:
            seen_fail = time.time()
        if (seen_fail and time.time() - seen_fail >= 10) or time.time() - start >= wait:
            return items
        time.sleep(2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", default=str(V2 / "v2_catalog.csv"))
    ap.add_argument("--per-scenario", type=int, default=3)
    ap.add_argument("--output-csv", default=str(V2 / "default_runs.csv"))
    ap.add_argument("--raw-dir", default=str(V2 / "default_raw"))
    ap.add_argument("--wait", type=int, default=40)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", default="", help="only scenarios whose name contains this text, e.g. v2-taint-fault")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if Path(a.output_csv).name in {"runs.csv", "v2_runs.csv"}:
        raise SystemExit("Refusing to write to a Volcano results file.")

    with open(a.catalog, newline="") as catalog_file:
        cat = [r for r in csv.DictReader(catalog_file)
               if r["injected_cause"] not in SKIP_CLASSES
               and r["scenario"] not in SKIP_SCENARIOS
               and a.only in r["scenario"]]
    plan = [(r, f"{r['scenario']}-d{k}") for r in cat for k in range(1, a.per_scenario + 1)]
    random.Random(2026).shuffle(plan)

    done = completed_run_ids(a.output_csv)
    todo = [p for p in plan if p[1] not in done]
    if a.limit:
        todo = todo[:a.limit]
    print(f"{len(plan)} planned, {len(done)} already done, running {len(todo)}")

    if a.dry_run:
        for r, run_id in todo:
            print(yaml.safe_dump_all(pods_for(r["scenario"], run_id), sort_keys=False))
        return

    Path(a.raw_dir).mkdir(parents=True, exist_ok=True)
    new = not Path(a.output_csv).exists()
    with open(a.output_csv, "a", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        if new:
            w.writeheader()
        for i, (r, run_id) in enumerate(todo, 1):
            print(f"[{i}/{len(todo)}] {run_id}")
            row = dict.fromkeys(FIELDS, "")
            row.update(run_id=run_id, scheduler="default", scenario=r["scenario"], injected_cause=r["injected_cause"],
                       time_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"))
            try:
                run_script(r["setup_script"])
                kubectl("create", "-f", "-", stdin=json.dumps({"apiVersion": "v1", "kind": "List",
                                                              "items": pods_for(r["scenario"], run_id)}))
                items = observe(run_id, a.wait)
                with open(Path(a.raw_dir) / f"{run_id}.json", "w") as raw_file:
                    json.dump(items, raw_file, indent=2)
                row["scheduled"] = str(bool(items) and all(p["spec"].get("nodeName") for p in items))
                row["pod_states"] = "|".join(sorted({p["status"].get("phase", "") for p in items}))
                msgs = [c.get("message", "") for p in items for c in p["status"].get("conditions", [])
                        if c["type"] == "PodScheduled" and c["status"] == "False"]
                row["pod_event_message"] = msgs[0] if msgs else ""
            except Exception as e:  # noqa: BLE001
                row["run_error"] = f"{type(e).__name__}: {e}"[:300]
            finally:
                try:
                    kubectl("delete", "pods", "-l", f"run={run_id}", "--ignore-not-found", "--wait=true", timeout=90)
                except Exception as e:  # noqa: BLE001
                    row["cleanup_error"] = f"{type(e).__name__}: {e}"[:300]
                try:
                    run_script(r["teardown_script"])
                except Exception as e:  # noqa: BLE001
                    row["cleanup_error"] = (row["cleanup_error"] + f" teardown: {e}")[:300]
            w.writerow(row)
            f.flush()
            if row["run_error"] or row["cleanup_error"]:
                raise RuntimeError(
                    f"Stopping after {run_id}: "
                    f"run_error={row['run_error']}; "
                    f"cleanup_error={row['cleanup_error']}")
    print("done ->", a.output_csv)


if __name__ == "__main__":
    launch(main)
