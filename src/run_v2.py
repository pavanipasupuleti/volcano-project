#!/usr/bin/env python3
"""Run the Dataset v2 plan with the frozen v1 runner. Never touches data/processed/runs.csv.
  python src/run_v2.py --limit 2 --output-csv /tmp/v2_try.csv --raw-dir /tmp/v2_raw   # trial
  python src/run_v2.py                                                                 # all 120
Safe to stop and restart: finished run_ids are skipped."""
import argparse
import csv
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
import run_scenario as rs  # noqa: E402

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
        subprocess.run(["bash", str(path)], check=True)


def done_ids(csv_path):
    p = Path(csv_path)
    if not p.exists():
        return set()
    with p.open() as f:
        return {r.get("run_id") for r in csv.DictReader(f)}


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
    plan = list(csv.DictReader(open(a.plan)))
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
        try:
            script(scen_dir / setup if setup else None)
            rs.run_scenario(s, p["run_id"], a.wait, Path(a.output_csv), Path(a.raw_dir))
        finally:
            if teardown:
                try:
                    script(scen_dir / teardown)
                except subprocess.CalledProcessError as e:
                    print("  WARNING: teardown failed:", e)
    print("done ->", a.output_csv)


if __name__ == "__main__":
    main()
