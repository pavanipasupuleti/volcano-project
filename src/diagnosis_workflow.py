"""Structured, offline diagnosis from observed Kubernetes evidence."""
import argparse
import hashlib
import json
from pathlib import Path

from analyze_recovery_job import analyze_job
from node_eligibility import check_node
from resource_accounting import node_capacity
from volcano_job_adapter import map_job_replicas


def diagnose(evidence):
    # Exclude injected causes, expected labels, and experiment answers.
    observed = {
        key: evidence[key]
        for key in (
            "context", "namespace", "job", "nodes", "pods",
            "collection_started_at", "collection_finished_at",
        )
        if key in evidence
    }
    fingerprint = hashlib.sha256(
        json.dumps(observed, sort_keys=True).encode()
    ).hexdigest()

    result = {
        "schema_version": 1,
        "status": "unknown",
        "lifecycle": {"state": "unknown", "counts": {}},
        "scheduling_action": {
            "decision": "withhold",
            "reason": "Diagnosis has not established a safe decision.",
            "scope": "this snapshot only",
        },
        "evidence": {
            "sha256": fingerprint,
            "context": observed.get("context"),
            "namespace": observed.get("namespace"),
            "collection_started_at": observed.get("collection_started_at"),
            "collection_finished_at": observed.get("collection_finished_at"),
        },
        "blockers": [],
        "supported_checks": [
            "CPU, memory and pod-slot requests against available capacity",
            "node selectors",
            "taints and tolerations within the existing eligibility model",
            "node readiness, deletion and cordon state",
            "bounded replica placement and recorded gang minimums",
        ],
        "uncertainty": [
            "Sequential observations are not an atomic cluster snapshot.",
            "Evidence freshness has not yet been validated.",
            "Volcano admission and application readiness are not established.",
        ],
        "resource_accounting": {},
        "eligibility": [],
        "placement_analysis": None,
        "repair_candidates": [],
        "execution_authorized": False,
    }

    try:
        mapping = map_job_replicas(observed)
        capacity = node_capacity(observed)
        analysis = analyze_job(observed)

        result["resource_accounting"] = capacity
        result["placement_analysis"] = analysis
        result["evidence"]["job_uid"] = mapping["job_uid"]

        for replica in mapping["replicas"]:
            if replica["state"] not in ("waiting", "missing"):
                continue
            for node in observed["nodes"]["items"]:
                name = node["metadata"]["name"]
                report = check_node(
                    replica["requirement"], node, capacity[name]["available"]
                )
                reference = {
                    "task": replica["task"],
                    "replica_index": replica["replica_index"],
                    "node": name,
                }
                result["eligibility"].append({**reference, **report})
                for blocker in report["blockers"]:
                    result["blockers"].append({
                        **reference,
                        **blocker,
                        "scope": "replica_node_pair",
                    })

        states = [
            analysis["all_remaining"]["status"],
            analysis["minimum_group"]["status"],
        ]
        if "unknown" in states:
            result["status"] = "unknown"
        elif "infeasible" in states:
            result["status"] = "blocked_under_supported_checks"
        else:
            result["status"] = "feasible_under_supported_checks"

        counts = dict(mapping["counts"])
        remaining = counts["waiting"] + counts["missing"]
        total = sum(counts.values())
        lifecycle = "pending" if remaining else "assigned_or_completed"
        if total > 0 and counts["completed"] == total:
            lifecycle = "completed_in_snapshot"
            result["scheduling_action"] = {
                "decision": "no_scheduling_repair",
                "reason": (
                    "All mapped replicas report Succeeded; "
                    "none are waiting or missing."
                ),
                "scope": "this snapshot only",
            }
        elif remaining == 0 and total > 0 and "unknown" not in states:
            result["scheduling_action"] = {
                "decision": "no_scheduling_repair",
                "reason": "All replicas are assigned or completed in this snapshot.",
                "scope": "this snapshot only",
            }
        elif result["status"] == "blocked_under_supported_checks":
            result["scheduling_action"] = {
                "decision": "planning_required",
                "reason": "Supported placement checks found infeasibility.",
                "scope": "this snapshot only",
            }
        result["lifecycle"] = {
            "state": lifecycle if total else "unknown",
            "counts": counts,
            "remaining_replicas": remaining,
            "application_completion_verified": False,
        }

        for key in ("all_remaining", "minimum_group"):
            report = analysis[key]
            if report["status"] == "unknown":
                result["uncertainty"].append(
                    f"{key}: {report.get('reason', 'Unknown placement result')}"
                )
        if analysis.get("uses_provisional_templates"):
            result["uncertainty"].append(
                "Some replicas use templates rather than observed admitted pods."
            )

    except (ValueError, KeyError, TypeError) as error:
        result["status"] = "refused_invalid_or_unsupported_evidence"
        result["uncertainty"].append(f"{type(error).__name__}: {error}")

    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if args.output.exists():
        parser.error("Output exists; choose a new path.")
    result = diagnose(json.loads(args.input.read_text()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print("Diagnosis:", result["status"])
    print("Lifecycle:", result["lifecycle"]["state"])
    print("Scheduling action:", result["scheduling_action"]["decision"])
    print("Saved:", args.output)


if __name__ == "__main__":
    main()
