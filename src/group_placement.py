"""Bounded placement search for a group of unassigned pods.

Checks only constraints supported by node_eligibility.
Does not reserve resources or modify the cluster.
"""
from copy import deepcopy
from time import monotonic

from node_eligibility import check_node, validate_supported_spec
from resource_accounting import pod_requests


def find_placement(pods, nodes, available, max_states=10000,
                   timeout_seconds=2.0):
    if max_states <= 0 or timeout_seconds <= 0:
        raise ValueError("Search limits must be positive")
    if len(pods) > 64:
        return {
            "status": "unknown", "placements": [],
            "reason": "Prototype supports at most 64 pods per search",
            "states": 0,
        }

    deadline = monotonic() + timeout_seconds
    names = [node["metadata"]["name"] for node in nodes]
    if len(set(names)) != len(names):
        raise ValueError("Duplicate node names")

    remaining = {}
    for name in names:
        if name not in available:
            raise ValueError(f"Missing available capacity for node: {name}")
        remaining[name] = deepcopy(available[name])

    requests = []
    candidates = []
    reports = []
    for index, pod in enumerate(pods):
        validate_supported_spec(pod["spec"])
        request = pod_requests(pod)
        requests.append(request)
        eligible = []
        node_reports = []
        for node in nodes:
            if monotonic() >= deadline:
                return {
                    "status": "unknown", "placements": [],
                    "reason": "Time limit reached during eligibility checks",
                    "states": 0,
                }
            name = node["metadata"]["name"]
            report = check_node(pod, node, remaining[name])
            node_reports.append(report)
            if report["fits_supported_checks"]:
                eligible.append(name)
        candidates.append(eligible)
        reports.append({"pod_index": index, "nodes": node_reports})

    impossible = [
        index for index, choices in enumerate(candidates) if not choices
    ]
    if impossible:
        return {
            "status": "infeasible", "placements": [],
            "reason": "Some pods have no eligible node under supported checks",
            "unplaceable_pod_indices": impossible,
            "node_reports": reports, "states": 0,
        }

    # Try the most constrained pods first.
    order = sorted(
        range(len(pods)),
        key=lambda i: (
            len(candidates[i]),
            -requests[i]["cpu_m"],
            -requests[i]["memory_bytes"],
            i,
        ),
    )
    assignments = {}
    states = 0

    class SearchLimit(Exception):
        pass

    def search(depth):
        nonlocal states
        if monotonic() >= deadline:
            raise SearchLimit()
        if depth == len(order):
            return True

        index = order[depth]
        request = requests[index]
        for name in candidates[index]:
            if states >= max_states or monotonic() >= deadline:
                raise SearchLimit()
            states += 1
            if any(request[key] > remaining[name][key] for key in request):
                continue

            for key in request:
                remaining[name][key] -= request[key]
            assignments[index] = name

            if search(depth + 1):
                return True

            del assignments[index]
            for key in request:
                remaining[name][key] += request[key]
        return False

    try:
        fits = search(0)
    except SearchLimit:
        return {
            "status": "unknown", "placements": [],
            "reason": "Search budget exhausted; infeasibility not established",
            "states": states,
        }

    return {
        "status": "feasible" if fits else "infeasible",
        "placements": [
            {"pod_index": index, "node": assignments[index]}
            for index in sorted(assignments)
        ] if fits else [],
        "reason": (
            "All supplied pods fit under supported checks"
            if fits else
            "Exhaustive search found no placement under supported checks"
        ),
        "states": states,
    }
