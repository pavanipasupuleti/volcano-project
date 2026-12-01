"""Bounded, offline planning of simulated-node additions."""
from copy import deepcopy
from time import monotonic

from analyze_recovery_job import analyze_job
from recovery_candidates import build_node_candidate, validate_resources
from recovery_policy import validate_policy
from resource_accounting import pod_requests
from simulate_recovery import simulate_additions
from volcano_job_adapter import map_job_replicas


def plan_node_additions(evidence, policy, experiment, overhead, active_taints):
    validate_policy(policy)
    validate_resources(overhead, "overhead")
    if evidence.get("context") != policy["context"]:
        raise ValueError("Evidence context does not match policy")
    if any(taint not in policy["removable_taints"] for taint in active_taints):
        raise ValueError("Unsupported active experiment taint")

    started = monotonic()
    deadline = started + policy["limits"]["planning_timeout_seconds"]
    mapping = map_job_replicas(evidence)
    key = policy["experiment_label_key"]

    for task in evidence["job"]["spec"]["tasks"]:
        selector = task["template"]["spec"].get("nodeSelector", {})
        if selector.get(key) != experiment:
            raise ValueError("Job template lacks experiment isolation")

    records = [
        record for record in mapping["replicas"]
        if record["state"] in ("waiting", "missing")
    ]
    for record in records:
        selector = record["requirement"]["spec"].get("nodeSelector", {})
        if selector.get(key) != experiment:
            raise ValueError("Remaining replica lacks experiment isolation")

    baseline = analyze_job(evidence)
    state = baseline["all_remaining"]["status"]
    if state == "unknown":
        return {
            "status": "unknown", "actions": [],
            "reason": "Baseline placement is uncertain",
            "baseline": baseline,
        }
    if state == "feasible":
        return {
            "status": "no_capacity_change_needed", "actions": [],
            "reason": (
                "Supported placement checks already pass; "
                "this does not prove the job is healthy"
            ),
            "baseline": baseline,
        }

    selectors = [
        record["requirement"]["spec"].get("nodeSelector", {})
        for record in records
    ]
    if not selectors or any(selector != selectors[0] for selector in selectors):
        return {
            "status": "no_plan_found", "actions": [],
            "reason": "This strategy requires one shared selector",
        }

    requests = [
        pod_requests(record["requirement"]) for record in records
    ]
    requests.sort(
        key=lambda request: (-request["cpu_m"], -request["memory_bytes"])
    )
    existing = {
        node["metadata"]["name"] for node in evidence["nodes"]["items"]
    }
    attempted = 0
    rejections = []
    uncertain = False
    max_nodes = min(
        policy["limits"]["max_added_nodes"],
        policy["limits"]["max_repair_actions"],
        len(requests),
    )

    for count in range(1, max_nodes + 1):
        if monotonic() >= deadline:
            return {
                "status": "unknown", "actions": [],
                "reason": "Planning time budget exhausted",
            }
        if attempted >= policy["limits"]["max_candidate_plans"]:
            break
        attempted += 1

        # A bounded heuristic, not exhaustive bin packing.
        buckets = [
            {"cpu_m": 0, "memory_bytes": 0, "pods": 0}
            for _ in range(count)
        ]
        for index, request in enumerate(requests):
            bucket = buckets[index % count]
            for resource, value in request.items():
                bucket[resource] += value

        candidates = []
        serial = 0
        try:
            for bucket in buckets:
                while f"recovery-{experiment}-{serial}" in existing:
                    serial += 1
                name = f"recovery-{experiment}-{serial}"
                serial += 1
                candidates.append(build_node_candidate(
                    policy, experiment, name, bucket, overhead,
                    selectors[0], active_taints,
                ))
            result = simulate_additions(
                evidence, candidates, policy, experiment, active_taints
            )
        except ValueError as error:
            rejections.append({"node_count": count, "reason": str(error)})
            continue

        if monotonic() >= deadline:
            return {
                "status": "unknown", "actions": [],
                "reason": "Planning time budget exhausted after simulation",
            }

        predicted = result["analysis"]["all_remaining"]["status"]
        if predicted == "feasible":
            return {
                "status": "proposed",
                "mode": "plan_only",
                "actions": deepcopy(candidates),
                "predicted_analysis": result["analysis"],
                "candidate_plans_checked": attempted,
                "uses_provisional_templates":
                    mapping["template_requirements_are_provisional"],
                "reason": "First feasible node-addition proposal from this strategy",
                "limitations": [
                    "Not an optimal or exhaustive recovery search",
                    "May add more capacity than needed by ignoring existing usable slots",
                    "Overhead and fault provenance need independent validation",
                    "No actions were executed",
                ],
            }
        uncertain = uncertain or predicted == "unknown"
        rejections.append({"node_count": count, "reason": predicted})

    return {
        "status": "unknown" if uncertain else "no_plan_found",
        "actions": [],
        "candidate_plans_checked": attempted,
        "rejections": rejections,
        "reason": (
            "This bounded node-addition strategy found no verified proposal; "
            "this does not prove recovery is impossible"
        ),
    }
