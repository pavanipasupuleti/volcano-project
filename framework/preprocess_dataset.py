#!/usr/bin/env python3
"""Validate the dataset and build a clean per-run events table.

Early runs stored FailedScheduling events that belong to pods of *earlier*
runs (they were matched by pod name, not pod UID). This script keeps only the
events whose pod UID belongs to the run. The raw JSON files are never changed.

Checks:
  * run_id is unique and every row has a raw JSON file
  * the CSV row equals the "run" record inside the raw file
Output:
  * data/processed/run_events.csv   (clean events, one row per event)

Example:
    python3 framework/preprocess_dataset.py
"""

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import List, Optional

import config

EVENT_FIELDS = ["run_id", "event_time", "pod_name", "reason", "count", "message"]


def clean_events(run_id: str, raw: dict) -> tuple:
    """Return (events_of_this_run, number_of_stale_events_dropped)."""
    pod_uids = {pod.get("metadata", {}).get("uid") for pod in raw.get("pods", [])}
    pod_uids.discard(None)
    kept, dropped = [], 0
    for event in raw.get("events", []):
        involved = event.get("involvedObject", {})
        if involved.get("uid") in pod_uids:
            kept.append({
                "run_id": run_id,
                "event_time": event.get("lastTimestamp")
                or event.get("metadata", {}).get("creationTimestamp", ""),
                "pod_name": involved.get("name", ""),
                "reason": event.get("reason", ""),
                "count": event.get("count", 1),
                "message": event.get("message", ""),
            })
        else:
            dropped += 1
    return kept, dropped


def row_matches_raw(row: dict, raw: dict) -> bool:
    """True when every CSV field equals the saved run record (as text)."""
    saved = raw.get("run", {})

    def as_text(value) -> str:
        return "" if value is None else str(value)

    return all(as_text(saved.get(field)) == row[field] for field in config.RUN_FIELDS)


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--runs-csv", type=Path, default=config.RUNS_CSV)
    parser.add_argument("--raw-dir", type=Path, default=config.RAW_DATA_DIR)
    parser.add_argument("--output", type=Path, default=config.RUN_EVENTS_CSV)
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    with open(args.runs_csv, newline="") as file:
        rows = list(csv.DictReader(file))

    problems: List[str] = []
    ids = [row["run_id"] for row in rows]
    if len(ids) != len(set(ids)):
        problems.append("Duplicate run_id values in the dataset.")

    events: List[dict] = []
    dropped_total = runs_with_stale = 0
    for row in rows:
        raw_path = args.raw_dir / f"{row['run_id']}.json"
        if not raw_path.is_file():
            problems.append(f"Missing raw file: {raw_path.name}")
            continue
        with open(raw_path) as file:
            raw = json.load(file)
        if not row_matches_raw(row, raw):
            problems.append(f"CSV row differs from raw record: {row['run_id']}")
        kept, dropped = clean_events(row["run_id"], raw)
        events.extend(kept)
        dropped_total += dropped
        runs_with_stale += bool(dropped)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=EVENT_FIELDS)
        writer.writeheader()
        writer.writerows(events)

    print(f"Runs checked:              {len(rows)}")
    print(f"Clean events written:      {len(events)}  -> {args.output}")
    print(f"Stale events dropped:      {dropped_total} (in {runs_with_stale} runs)")
    print(f"Validation problems:       {len(problems)}")
    for problem in problems:
        print(f"  - {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
