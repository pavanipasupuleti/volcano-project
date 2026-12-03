#!/usr/bin/env python3
"""Run one Volcano scheduling scenario and record what the scheduler did.

For one scenario it applies the Job manifest, waits until all pods are placed
on a node (or the wait time ends), collects the evidence from the Kubernetes
API, deletes the Job again, and saves:

  * one raw JSON file with the full evidence  (data/raw/<run_id>.json)
  * one summary row in the dataset            (data/processed/runs.csv)


"""

import argparse
from experiment_session import current, launch
import csv
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

import config
from config import Scenario
import kube
import yaml

def kubectl(*args, **kwargs):
    return current().command(*args, **kwargs)

def kubectl_json(*args, **kwargs):
    return json.loads(kubectl(*args, "-o", "json", **kwargs))

def list_pods_of_job(name):
    session = current()
    record = next((r for r in session.records if r["resource"] == "jobs.batch.volcano.sh" and r["name"] == name), None)
    if record is None or not record["uid"]:
        raise RuntimeError("Cannot observe pods without a recorded Job UID")
    return [pod for pod in kube.list_pods_of_job(name, scope=session.scope)
            if any(owner.get("uid") == record["uid"] for owner in pod.get("metadata", {}).get("ownerReferences", []))]


def parse_timestamp(value: Optional[str]) -> Optional[dt.datetime]:
    if not value:
        return None
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def default_run_id(scenario: str) -> str:
    return f"{scenario}_{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}"


# --------------------------------------------------------------------------
# Running the experiment
# --------------------------------------------------------------------------

def remove_leftovers(job_name: str) -> None:
    """Delete only this session's recorded Job; never remove foreign leftovers."""
    session = current()
    if any(r["resource"] == "jobs.batch.volcano.sh" and r["name"] == job_name for r in session.records):
        session.delete("jobs.batch.volcano.sh", job_name)


def expected_pod_count(job: dict) -> int:
    tasks = job.get("spec", {}).get("tasks", [])
    count = sum(int(task.get("replicas", 1)) for task in tasks)
    if count < 1:
        raise RuntimeError("The Volcano Job has no expected task replicas.")
    return count


def all_pods_placed(pods: List[dict], expected: int) -> bool:
    return len(pods) >= expected and all(
        pod.get("spec", {}).get("nodeName") for pod in pods
    )


def apply_and_wait(scenario: Scenario, wait_seconds: int, raw: dict) -> dict:
    """Apply the manifest and wait for placement.

    Returns {"scheduled", "wall_clock_s", "job_uid"}. The wall-clock timer
    starts immediately before `kubectl apply`.
    """
    job_name = scenario.name

    started = time.monotonic()
    with open(scenario.manifest) as stream:
        job = current().create(yaml.safe_load(stream))
    raw["job"] = job
    outcome = {
        "scheduled": False,
        "wall_clock_s": None,
        "job_uid": job.get("metadata", {}).get("uid"),
    }
    expected = expected_pod_count(job)

    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if all_pods_placed(list_pods_of_job(job_name), expected):
            outcome["scheduled"] = True
            outcome["wall_clock_s"] = round(time.monotonic() - started, 3)
            break
        time.sleep(min(config.POLL_INTERVAL_SECONDS,
                       max(0, deadline - time.monotonic())))
    return outcome


# --------------------------------------------------------------------------
# Collecting evidence
# --------------------------------------------------------------------------

def find_podgroup(job_uid: Optional[str]) -> dict:
    """Return the PodGroup owned by this exact Job instance (not just name)."""
    if not job_uid:
        return {}
    for group in kubectl_json("get", "podgroups")["items"]:
        owners = group.get("metadata", {}).get("ownerReferences", [])
        if any(owner.get("uid") == job_uid for owner in owners):
            return group
    return {}


def failed_scheduling_events(pods: List[dict]) -> List[dict]:
    pod_uids = {pod.get("metadata", {}).get("uid") for pod in pods}
    pod_uids.discard(None)
    events = [
        event for event in kubectl_json("get", "events")["items"]
        if event.get("involvedObject", {}).get("uid") in pod_uids
        and event.get("reason") == "FailedScheduling"
    ]
    events.sort(key=lambda e: e.get("metadata", {}).get("creationTimestamp", ""))
    return events


def pod_scheduling_latencies(pods: List[dict]) -> Dict[str, float]:
    """Seconds from pod creation to the PodScheduled=True condition."""
    latencies = {}
    for pod in pods:
        metadata = pod.get("metadata", {})
        created = parse_timestamp(metadata.get("creationTimestamp"))
        conditions = pod.get("status", {}).get("conditions", [])
        scheduled = next(
            (c for c in conditions
             if c.get("type") == "PodScheduled" and c.get("status") == "True"),
            None,
        )
        if created and scheduled:
            transitioned = parse_timestamp(scheduled.get("lastTransitionTime"))
            if transitioned:
                latencies[metadata.get("name", "unknown")] = round(
                    (transitioned - created).total_seconds(), 3
                )
    return latencies


def collect_evidence(scenario: Scenario, job_uid: Optional[str], raw: dict,
                     errors: List[str]) -> dict:
    """Fetch job, pods, podgroup and events. Failures are recorded, not raised."""
    evidence = {"pods": [], "podgroup": {}, "events": []}

    steps = (
        ("Job", lambda: raw.__setitem__(
            "job", kubectl_json("get", "job.batch.volcano.sh", scenario.name))),
        ("Pod", lambda: evidence.__setitem__(
            "pods", list_pods_of_job(scenario.name))),
        ("PodGroup", lambda: evidence.__setitem__(
            "podgroup", find_podgroup(job_uid))),
    )
    for label, step in steps:
        try:
            step()
        except Exception as exc:  # keep collecting the remaining evidence
            errors.append(f"{label} capture: {exc}")

    try:
        evidence["events"] = failed_scheduling_events(evidence["pods"])
    except Exception as exc:
        errors.append(f"Event capture: {exc}")

    raw["pods"] = evidence["pods"]
    raw["podgroup"] = evidence["podgroup"]
    raw["events"] = evidence["events"]
    return evidence


def cleanup(scenario: Scenario) -> str:
    """Delete the scenario resources. Returns an error text, or ''."""
    try:
        remove_leftovers(scenario.name)
        return ""
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


# --------------------------------------------------------------------------
# Saving results
# --------------------------------------------------------------------------

def append_csv_row(csv_path: Path, row: dict) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    needs_header = not csv_path.exists() or csv_path.stat().st_size == 0
    with open(csv_path, "a", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=config.RUN_FIELDS)
        if needs_header:
            writer.writeheader()
        writer.writerow(row)


def build_row(scenario: Scenario, run_id: str, outcome: dict, evidence: dict,
              latencies: Dict[str, float], run_error: str,
              cleanup_error: str) -> dict:
    podgroup = evidence["podgroup"]
    conditions = podgroup.get("status", {}).get("conditions", [])
    podgroup_message = next(
        (c.get("message", "") for c in conditions if c.get("type") == "Unschedulable"),
        "",
    )
    events = evidence["events"]
    pod_states = ",".join(sorted({
        pod.get("status", {}).get("phase", "Unknown") for pod in evidence["pods"]
    }))
    return {
        "run_id": run_id,
        "time_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "scheduler": config.SCHEDULER_NAME,
        "scenario": scenario.name,
        "injected_cause": scenario.injected_cause,
        "scheduled": outcome["scheduled"],
        "wall_clock_to_assignment_s": outcome["wall_clock_s"],
        # Slowest pod of the run, measured from API timestamps.
        "api_timestamp_latency_s": max(latencies.values()) if latencies else None,
        "pod_states": pod_states,
        "podgroup_phase": podgroup.get("status", {}).get("phase", ""),
        "podgroup_message": podgroup_message,
        "pod_event_message": events[-1].get("message", "") if events else "",
        "run_error": run_error,
        "cleanup_error": cleanup_error,
    }


def validate_run(run_id: str, wait_seconds: int, csv_path: Path, raw_dir: Path) -> None:
    """Reject invalid output settings before modifying the cluster."""
    if wait_seconds <= 0:
        raise ValueError("Wait time must be positive.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", run_id):
        raise ValueError("Run IDs must contain only letters, digits, dots, underscores, or hyphens.")
    if (raw_dir / f"{run_id}.json").exists():
        raise ValueError(f"Raw evidence already exists for run ID: {run_id}")
    if csv_path.exists() and csv_path.stat().st_size:
        with open(csv_path, newline="") as file:
            reader = csv.DictReader(file)
            if reader.fieldnames != config.RUN_FIELDS:
                raise ValueError("The output CSV header does not match the current dataset schema.")
            if any(row["run_id"] == run_id for row in reader):
                raise ValueError(f"Run ID already exists in the dataset: {run_id}")


def run_scenario(scenario: Scenario, run_id: str, wait_seconds: int,
                 csv_path: Path, raw_dir: Path) -> dict:
    """Run one experiment, save raw JSON and a CSV row, return the row."""
    validate_run(run_id, wait_seconds, csv_path, raw_dir)
    raw = {"job": None, "podgroup": None, "events": [], "pods": [],
           "api_timestamp_latencies_s": {}}
    outcome = {"scheduled": False, "wall_clock_s": None, "job_uid": None}
    errors: List[str] = []
    run_error = ""

    try:
        try:
            outcome = apply_and_wait(scenario, wait_seconds, raw)
        except Exception as exc:
            run_error = f"{type(exc).__name__}: {exc}"
            print(f"RUN ERROR: {run_error}", file=sys.stderr)

        # Evidence is collected before the workload is deleted.
        evidence = collect_evidence(scenario, outcome["job_uid"], raw, errors)
        latencies = pod_scheduling_latencies(evidence["pods"])
        raw["api_timestamp_latencies_s"] = latencies
    finally:
        cleanup_error = cleanup(scenario)
    if cleanup_error:
        print(f"CLEANUP ERROR: {cleanup_error}", file=sys.stderr)

    if errors:
        capture_text = " | ".join(errors)
        run_error = f"{run_error} | Capture errors: {capture_text}" if run_error else capture_text

    row = build_row(scenario, run_id, outcome, evidence, latencies,
                    run_error, cleanup_error)
    raw["run"] = row
    raw["capture_errors"] = errors

    raw_dir.mkdir(parents=True, exist_ok=True)
    with open(raw_dir / f"{run_id}.json", "w") as file:
        json.dump(raw, file, indent=2)
    append_csv_row(csv_path, row)
    return row


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run one scheduling scenario and record the result.")
    parser.add_argument("scenario",
                        help="Scenario name from scenarios/v1/scenario_catalog.csv")
    parser.add_argument("--run-id", help="Identifier of this run "
                        "(default: <scenario>_<timestamp>)")
    parser.add_argument("--wait", type=int, default=config.DEFAULT_WAIT_SECONDS,
                        help="Seconds to wait for scheduling (default: %(default)s)")
    parser.add_argument("--output-csv", type=Path, default=config.RUNS_CSV,
                        help="Dataset CSV to append to (default: %(default)s)")
    parser.add_argument("--raw-dir", type=Path, default=config.RAW_DATA_DIR,
                        help="Folder for raw JSON files (default: %(default)s)")
    args = parser.parse_args(argv)
    if args.wait <= 0:
        parser.error("--wait must be positive")
    return args


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    catalog = config.catalog_by_name()
    if args.scenario not in catalog:
        print(f"Unknown scenario '{args.scenario}'. Available: "
              f"{', '.join(catalog)}", file=sys.stderr)
        return 2
    scenario = catalog[args.scenario]
    if not scenario.manifest.is_file():
        print(f"Manifest not found: {scenario.manifest}", file=sys.stderr)
        return 2

    run_id = args.run_id or default_run_id(scenario.name)
    # Share the same fault setup and teardown for single and batch runs.
    from run_batch import run_one

    config.BATCH_LOG_DIR.mkdir(parents=True, exist_ok=True)
    return 1 if run_one(scenario, run_id, args) else 0


if __name__ == "__main__":
    sys.exit(launch(main))
