#!/usr/bin/env python3
"""Run one Volcano scheduling scenario and save its measurements."""

import csv
import datetime
import json
import os
import subprocess
import sys
import time
from pathlib import Path

if len(sys.argv) not in (4, 5):
    print(
        "Usage: run_scenario.py <scenario.yaml> "
        "<injected_cause> <run_id> [wait_seconds]",
        file=sys.stderr,
    )
    sys.exit(2)

scenario_path = Path(sys.argv[1])
truth = sys.argv[2]
run_id = sys.argv[3]
wait_s = int(sys.argv[4]) if len(sys.argv) == 5 else 20
job_name = scenario_path.stem

if not scenario_path.is_file():
    sys.exit(f"Scenario file not found: {scenario_path}")

CSV_FIELDS = [
    "run_id",
    "time_utc",
    "scheduler",
    "scenario",
    "injected_cause",
    "scheduled",
    "wall_clock_to_assignment_s",
    "api_timestamp_latency_s",
    "pod_states",
    "podgroup_phase",
    "podgroup_message",
    "pod_event_message",
    "run_error",
    "cleanup_error",
]

out_csv = Path("data/processed/runs.csv")
raw_path = Path("data/raw") / f"{run_id}.json"

wall_clock_s = None
api_latency_s = None
scheduled = False
expected = 0
job_uid = None
job_doc = {}
pod_items = []
podgroup = {}
events = []
capture_errors = []
run_error = ""
cleanup_error = ""
apply_attempted = False
started = time.monotonic()

raw = {
    "job": None,
    "podgroup": None,
    "events": [],
    "pods": [],
    "api_timestamp_latencies_s": {},
}


def kubectl(*args, timeout=30):
    """Run kubectl and raise an informative error on failure."""
    command = ["kubectl", *map(str, args)]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Command timed out after {timeout}s: {' '.join(command)}"
        ) from exc

    if result.returncode != 0:
        details = (result.stderr or result.stdout).strip()
        raise RuntimeError(
            f"Command failed (exit {result.returncode}): "
            f"{' '.join(command)}\n{details}"
        )

    return result.stdout


def get_pods():
    result = kubectl(
        "get", "pods",
        "-l", f"volcano.sh/job-name={job_name}",
        "-o", "json",
    )
    return json.loads(result)["items"]


def parse_timestamp(value):
    if not value:
        return None
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


def append_csv_row(row):
    """Preserve historical rows and migrate the old latency column."""
    out_csv.parent.mkdir(parents=True, exist_ok=True)

    if out_csv.exists() and out_csv.stat().st_size > 0:
        with open(out_csv, newline="") as file:
            reader = csv.DictReader(file)
            old_fields = reader.fieldnames or []
            old_rows = list(reader)

        if old_fields != CSV_FIELDS:
            migrated = []
            for old in old_rows:
                item = {field: old.get(field, "") for field in CSV_FIELDS}

                # Previous schedule_latency_s was a wall-clock measurement.
                if (
                    not item["wall_clock_to_assignment_s"]
                    and old.get("schedule_latency_s") not in (None, "")
                ):
                    item["wall_clock_to_assignment_s"] = (
                        old["schedule_latency_s"]
                    )

                migrated.append(item)

            temp_csv = out_csv.with_suffix(".csv.tmp")
            with open(temp_csv, "w", newline="") as file:
                writer = csv.DictWriter(file, fieldnames=CSV_FIELDS)
                writer.writeheader()
                writer.writerows(migrated)
            os.replace(temp_csv, out_csv)

    needs_header = (
        not out_csv.exists() or out_csv.stat().st_size == 0
    )
    with open(out_csv, "a", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=CSV_FIELDS)
        if needs_header:
            writer.writeheader()
        writer.writerow(row)


try:
    # Start the wall-clock timer before apply, matching the earlier runs.
    apply_attempted = True

    # Remove resources left by an earlier run of the same scenario.
    kubectl(
        "delete", "job.batch.volcano.sh", job_name,
        "--ignore-not-found=true",
        "--cascade=foreground",
        "--wait=true",
        timeout=45,
    )
    kubectl(
        "delete", "pods", "-l",
        f"volcano.sh/job-name={job_name}",
        "--ignore-not-found=true",
        "--wait=true",
        timeout=45,
    )

    # Create a fresh Job for this experiment.
    # Start timing immediately before apply.
    started = time.monotonic()
    kubectl("apply", "-f", scenario_path)

    job_doc = json.loads(
        kubectl("get", "job.batch.volcano.sh", job_name, "-o", "json")
    )
    job_uid = job_doc.get("metadata", {}).get("uid")
    raw["job"] = job_doc

    tasks = job_doc.get("spec", {}).get("tasks", [])
    expected = sum(int(task.get("replicas", 1)) for task in tasks)
    if expected < 1:
        raise RuntimeError("The Volcano Job has no expected task replicas.")

    deadline = time.monotonic() + wait_s

    while time.monotonic() < deadline:
        current_pods = get_pods()

        if (
            len(current_pods) >= expected
            and all(pod.get("spec", {}).get("nodeName") for pod in current_pods)
        ):
            scheduled = True
            wall_clock_s = round(time.monotonic() - started, 3)
            break

        time.sleep(min(1, max(0, deadline - time.monotonic())))

except Exception as exc:
    run_error = f"{type(exc).__name__}: {exc}"
    print(f"RUN ERROR: {run_error}", file=sys.stderr)

finally:
    # Collect evidence before deleting the workload.
    try:
        latest_job = json.loads(
            kubectl("get", "job.batch.volcano.sh", job_name, "-o", "json")
        )
        raw["job"] = latest_job
        job_uid = latest_job.get("metadata", {}).get("uid") or job_uid
    except Exception as exc:
        capture_errors.append(f"Job capture: {exc}")

    try:
        pod_items = get_pods()
        raw["pods"] = pod_items
    except Exception as exc:
        capture_errors.append(f"Pod capture: {exc}")

    try:
        all_groups = json.loads(
            kubectl("get", "podgroups", "-o", "json")
        )["items"]

        # Match the PodGroup to this exact Job instance, not just its name.
        if job_uid:
            for group in all_groups:
                owners = group.get("metadata", {}).get("ownerReferences", [])
                if any(owner.get("uid") == job_uid for owner in owners):
                    podgroup = group
                    break

        raw["podgroup"] = podgroup
    except Exception as exc:
        capture_errors.append(f"PodGroup capture: {exc}")

    try:
        all_events = json.loads(
            kubectl("get", "events", "-o", "json")
        )["items"]

        pod_names = {
            pod.get("metadata", {}).get("name") for pod in pod_items
        }
        events = [
            event for event in all_events
            if event.get("involvedObject", {}).get("name") in pod_names
            and event.get("reason") == "FailedScheduling"
        ]
        events.sort(
            key=lambda event: event.get("metadata", {}).get(
                "creationTimestamp", ""
            )
        )
        raw["events"] = events
    except Exception as exc:
        capture_errors.append(f"Event capture: {exc}")

    # API-based latency: Pod creationTimestamp to PodScheduled=True
    # condition lastTransitionTime, calculated separately for each Pod.
    per_pod_latency = {}

    for pod in pod_items:
        metadata = pod.get("metadata", {})
        pod_name = metadata.get("name", "unknown")
        created = parse_timestamp(metadata.get("creationTimestamp"))

        conditions = pod.get("status", {}).get("conditions", [])
        scheduled_condition = next(
            (
                condition for condition in conditions
                if condition.get("type") == "PodScheduled"
                and condition.get("status") == "True"
            ),
            None,
        )

        if created and scheduled_condition:
            transitioned = parse_timestamp(
                scheduled_condition.get("lastTransitionTime")
            )
            if transitioned:
                per_pod_latency[pod_name] = round(
                    (transitioned - created).total_seconds(), 3
                )

    raw["api_timestamp_latencies_s"] = per_pod_latency
    if per_pod_latency:
        # Use the slowest Pod's individual API-timestamp latency for the run.
        api_latency_s = max(per_pod_latency.values())

    # Always attempt bounded cleanup, even when the experiment failed.
    if apply_attempted:
        try:
            kubectl(
                "delete", "-f", scenario_path, "--wait=true",
                timeout=45,
            )
        except Exception as exc:
            cleanup_error = f"{type(exc).__name__}: {exc}"
            print(f"CLEANUP ERROR: {cleanup_error}", file=sys.stderr)

    if capture_errors and not run_error:
        run_error = " | ".join(capture_errors)
    elif capture_errors:
        run_error += " | Capture errors: " + " | ".join(capture_errors)

    pod_states = ",".join(
        sorted({
            pod.get("status", {}).get("phase", "Unknown")
            for pod in pod_items
        })
    )

    conditions = podgroup.get("status", {}).get("conditions", [])
    pg_message = next(
        (
            condition.get("message", "")
            for condition in conditions
            if condition.get("type") == "Unschedulable"
        ),
        "",
    )

    row = {
        "run_id": run_id,
        "time_utc": datetime.datetime.now(
            datetime.timezone.utc
        ).isoformat(timespec="seconds"),
        "scheduler": "volcano",
        "scenario": job_name,
        "injected_cause": truth,
        "scheduled": scheduled,
        "wall_clock_to_assignment_s": wall_clock_s,
        "api_timestamp_latency_s": api_latency_s,
        "pod_states": pod_states,
        "podgroup_phase": podgroup.get("status", {}).get("phase", ""),
        "podgroup_message": pg_message,
        "pod_event_message": events[-1].get("message", "") if events else "",
        "run_error": run_error,
        "cleanup_error": cleanup_error,
    }

    raw["run"] = row
    raw["capture_errors"] = capture_errors

    try:
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        with open(raw_path, "w") as file:
            json.dump(raw, file, indent=2)
    except Exception as exc:
        print(f"RAW DATA WRITE ERROR: {exc}", file=sys.stderr)
        run_error = (run_error + " | " if run_error else "") + str(exc)
        row["run_error"] = run_error

    try:
        append_csv_row(row)
    except Exception as exc:
        print(f"CSV WRITE ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

print(json.dumps(row, indent=2))

if run_error or cleanup_error:
    sys.exit(1)
