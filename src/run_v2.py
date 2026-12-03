#!/usr/bin/env python3
"""Run the Dataset v2 plan with the frozen v1 runner. Never touches data/processed/runs.csv.
  python src/run_v2.py --limit 2 --output-csv /tmp/v2_try.csv --raw-dir /tmp/v2_raw   # trial
  python src/run_v2.py                                                                 # all 120
Safe to stop and restart: finished run_ids are skipped."""
import argparse
from experiment_session import current, launch
import csv
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
import run_scenario as rs  # noqa: E402
from runner_history import completed_run_ids

V2 = Path("data/v2")
V2_SCENARIOS = Path("scenarios/v2")
REAL_V1_CSV = Path("data/processed/runs.csv").resolve()


def point_runner_at_v2():
    """The v1 Scenario.manifest reads SCENARIOS_DIR; redirect it to the v2 folder."""
    d = V2_SCENARIOS.resolve()
    for mod in (config, rs):
        if hasattr(mod, "SCENARIOS_DIR"):
            mod.SCENARIOS_DIR = d
    return d


def script(path):
    if path:
        current().fault_script(path)


def done_ids(csv_path):
    return completed_run_ids(csv_path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default=str(V2 / "v2_plan.csv"))
    ap.add_argument("--catalog", default=str(V2 / "v2_catalog.csv"))
    ap.add_argument("--output-csv", default=str(V2 / "v2_runs.csv"))
    ap.add_argument("--raw-dir", default=str(V2 / "raw"))
    ap.add_argument("--wait", type=int, default=45)
    ap.add_argument("--limit", type=int, default=0, help="run only the first N planned runs")
    a = ap.parse_args()

    if Path(a.output_csv).resolve() == REAL_V1_CSV:
        raise SystemExit("Refusing to write to the frozen v1 runs.csv.")
    scen_dir = point_runner_at_v2()
    scenarios = config.catalog_by_name(a.catalog)
    with open(a.plan, newline="") as plan_file:
        plan = list(csv.DictReader(plan_file))
    seen = done_ids(a.output_csv)
    todo = [p for p in plan if p["run_id"] not in seen]
    if a.limit:
        todo = todo[:a.limit]
    Path(a.raw_dir).mkdir(parents=True, exist_ok=True)
    print(f"{len(plan)} planned, {len(seen)} already done, running {len(todo)}")

    for i, p in enumerate(todo, 1):
        s = scenarios[p["scenario"]]
        setup = getattr(s, "setup_script", "") or ""
        teardown = getattr(s, "teardown_script", "") or ""
        print(f"[{i}/{len(todo)}] {p['run_id']}")
        prior_error = ""
        try:
            script(scen_dir / setup if setup else None)
            row = rs.run_scenario(
                s, p["run_id"], a.wait,
                Path(a.output_csv), Path(a.raw_dir))
            failures = [
                f"{key}: {row[key]}"
                for key in ("run_error", "cleanup_error")
                if row.get(key)
            ]
            if failures:
                raise RuntimeError(
                    f"Stopping after {p['run_id']}: "
                    + " | ".join(failures))
        except BaseException as exc:
            prior_error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            if teardown:
                try:
                    script(scen_dir / teardown)
                except Exception as exc:
                    marker = Path(str(a.output_csv) + ".blocked.json")
                    marker.parent.mkdir(parents=True, exist_ok=True)
                    evidence = {
                        "run_id": p["run_id"],
                        "scenario": p["scenario"],
                        "run_error": prior_error,
                        "teardown_error": f"{type(exc).__name__}: {exc}",
                    }
                    with marker.open("x") as marker_file:
                        json.dump(evidence, marker_file, indent=2)
                        marker_file.flush()
                        os.fsync(marker_file.fileno())
                    raise RuntimeError(
                        f"Teardown failed for {p['run_id']}; "
                        f"restart blocked by {marker}"
                    ) from exc
    print("done ->", a.output_csv)


if __name__ == "__main__":
    launch(main)
