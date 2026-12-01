"""Offline job placement analysis using collected evidence."""
import argparse
from copy import deepcopy
from itertools import combinations
import json
from pathlib import Path
from time import monotonic

from group_placement import find_placement
from node_eligibility import check_node
from resource_accounting import node_capacity, pod_requests
from volcano_job_adapter import map_job_replicas


def unknown(reason):
    return {"status": "unknown", "reason": reason, "placements": []}


def analyze_job(evidence):
    mapping = map_job_replicas(evidence)
    capacity = node_capacity(evidence)
    nodes = evidence["nodes"]["items"]
    by_name = {node["metadata"]["name"]: node for node in nodes}
    available = {
        name: row["available"] for name, row in capacity.items()
    }
    records = mapping["replicas"]
    remaining = [
        record for record in records
        if record["state"] in ("waiting", "missing")
    ]
    requirements = [record["requirement"] for record in remaining]

    # Verify existing assignments against supported checks. Their resources
    # are already subtracted, so restore only their own request for this check.
    pods_by_name = {
        (pod["metadata"]["namespace"], pod["metadata"]["name"]): pod
        for pod in evidence["pods"]["items"]
    }
    for record in records:
        if record["state"] != "assigned":
            continue
        pod = pods_by_name[(mapping["namespace"], record["pod_name"])]
        name = record["node"]
        if name not in by_name:
            raise ValueError("Assigned job node missing from snapshot")
        request = pod_requests(pod)
        own_capacity = {
            key: available[name][key] + request[key] for key in request
        }
        candidate = deepcopy(pod)
        candidate["spec"].pop("nodeName")
        report = check_node(candidate, by_name[name], own_capacity)
        if not report["fits_supported_checks"]:
            return {
                "counts": mapping["counts"],
                "all_remaining": unknown("Existing assignment needs investigation"),
                "minimum_group": unknown("Existing assignment needs investigation"),
                "assignment_issue": report,
            }

    def search(selected, **limits):
        result = find_placement(
            [requirements[i] for i in selected], nodes, available, **limits
        )
        for placement in result.get("placements", []):
            record = remaining[selected[placement["pod_index"]]]
            placement["task"] = record["task"]
            placement["replica_index"] = record["replica_index"]
        return result

    all_result = search(list(range(len(remaining))))

    assigned = {
        task: sum(
            record["state"] == "assigned" and record["task"] == task
            for record in records
        )
        for task in mapping["task_min_available"]
    }
    deficits = {
        task: max(0, minimum - assigned[task])
        for task, minimum in mapping["task_min_available"].items()
    }
    required_count = max(
        0,
        mapping["job_min_available"] - sum(assigned.values()),
        sum(deficits.values()),
    )

    if mapping["counts"]["completed"]:
        minimum_result = unknown(
            "Completed replicas require lifecycle-aware gang interpretation"
        )
    elif required_count == 0:
        minimum_result = {
            "status": "feasible", "placements": [],
            "reason": "Existing checked assignments meet the recorded minimums",
        }
    elif required_count > len(remaining):
        minimum_result = {
            "status": "infeasible", "placements": [],
            "reason": "Not enough remaining replicas to satisfy minimums",
        }
    elif required_count == len(remaining):
        minimum_result = deepcopy(all_result)
    else:
        # Shared limits across subset searches. Exhaustion is not infeasibility.
        deadline = monotonic() + 2.0
        states_left = 10000
        examined = 0
        minimum_result = {
            "status": "infeasible", "placements": [],
            "reason": "No minimum-sized group fits under supported checks",
        }
        for selected in combinations(range(len(remaining)), required_count):
            examined += 1
            seconds_left = deadline - monotonic()
            if examined > 1000 or states_left <= 0 or seconds_left <= 0:
                minimum_result = unknown("Minimum-group search budget exhausted")
                break
            if any(
                sum(remaining[i]["task"] == task for i in selected) < needed
                for task, needed in deficits.items()
            ):
                continue
            result = search(
                list(selected), max_states=states_left,
                timeout_seconds=seconds_left,
            )
            states_left -= result.get("states", 0)
            if result["status"] in ("feasible", "unknown"):
                minimum_result = result
                break

    return {
        "job_uid": mapping["job_uid"],
        "counts": mapping["counts"],
        "job_min_available": mapping["job_min_available"],
        "task_min_available": mapping["task_min_available"],
        "remaining_replica_order": [
            {"task": record["task"], "replica_index": record["replica_index"]}
            for record in remaining
        ],
        "uses_provisional_templates":
            mapping["template_requirements_are_provisional"],
        "all_remaining": all_result,
        "minimum_group": minimum_result,
        "scope": (
            "Supported resource and placement constraints only; "
            "not Volcano admission, application readiness, or recovery success"
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    args = parser.parse_args()
    evidence = json.loads(args.input.read_text())
    print(json.dumps(analyze_job(evidence), indent=2))


if __name__ == "__main__":
    main()
