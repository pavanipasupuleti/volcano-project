#!/usr/bin/env python3
"""Run every scenario in the catalog for a number of repetitions.

Example (3 rounds, all 7 scenarios -> 21 runs):
    python3 framework/run_batch.py --rounds 3
"""

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

import config
import run_scenario
from config import Scenario


def run_script(script, log_path) -> bool:
    """Run a setup/teardown shell script, logging output. True on success."""
    with open(log_path, "w") as log:
        result = subprocess.run(["bash", str(script)], stdout=log,
                                stderr=subprocess.STDOUT, check=False)
    return result.returncode == 0


def run_one(scenario: Scenario, run_id: str, args: argparse.Namespace) -> int:
    """Run setup, the scenario, and teardown. Return the number of failures."""
    run_scenario.validate_run(run_id, args.wait, args.output_csv, args.raw_dir)
    failures = 0
    setup_ok = True

    try:
        if scenario.setup_script:
            setup_ok = run_script(scenario.setup_script,
                                  config.BATCH_LOG_DIR / f"setup_{run_id}.log")
            if not setup_ok:
                print(f"SETUP FAILED: {run_id}")
                failures += 1

        if setup_ok:
            row = run_scenario.run_scenario(scenario, run_id, args.wait,
                                           args.output_csv, args.raw_dir)
            print(json.dumps(row, indent=2))
            if row["cleanup_error"]:
                raise RuntimeError(f"CLEANUP FAILED: {run_id}; stopping experiments.")
            if row["run_error"]:
                print(f"RUN FAILED: {run_id}: {row['run_error'] or row['cleanup_error']}")
                failures += 1
    finally:
        if scenario.teardown_script:
            if not run_script(scenario.teardown_script,
                              config.BATCH_LOG_DIR / f"teardown_{run_id}.log"):
                # Stop immediately: subsequent experiments would be contaminated.
                raise RuntimeError(f"TEARDOWN FAILED: {run_id}; stopping experiments.")

    return failures


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run all scenarios repeatedly.")
    parser.add_argument("--rounds", type=int, default=3,
                        help="Repetitions of the full scenario list (default: %(default)s)")
    parser.add_argument("--max-failures", type=int, default=5,
                        help="Stop after this many failed operations (default: %(default)s)")
    parser.add_argument("--wait", type=int, default=config.DEFAULT_WAIT_SECONDS,
                        help="Seconds to wait for scheduling (default: %(default)s)")
    parser.add_argument("--output-csv", type=Path, default=config.RUNS_CSV)
    parser.add_argument("--raw-dir", type=Path, default=config.RAW_DATA_DIR)
    args = parser.parse_args(argv)
    if args.rounds < 1:
        parser.error("--rounds must be a positive number")
    if args.wait <= 0 or args.max_failures <= 0:
        parser.error("--wait and --max-failures must be positive")
    return args


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    catalog = config.load_catalog()
    batch_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    config.BATCH_LOG_DIR.mkdir(parents=True, exist_ok=True)
    failures = 0

    try:
        for round_no in range(1, args.rounds + 1):
            print(f"=== Round {round_no} of {args.rounds} ===")
            for scenario in catalog:
                run_id = f"{scenario.name}_r{round_no}_{batch_id}"
                print(f">>> {run_id}")
                failures += run_one(scenario, run_id, args)
                if failures >= args.max_failures:
                    print(f"Too many failures ({failures}). Stopping.")
                    return 1
    except KeyboardInterrupt:
        print("Interrupted")
        return 130

    print(f"Batch finished. Failed operations: {failures}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
