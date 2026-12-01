"""Offline simulation of proposed node additions."""
from copy import deepcopy

from analyze_recovery_job import analyze_job
from recovery_candidates import build_node_candidate
from recovery_policy import validate_policy


def simulate_additions(evidence, candidates, policy, experiment,
                       active_taints):
    validate_policy(policy)
    if evidence.get("context") != policy["context"]:
        raise ValueError("Evidence context does not match policy")
    if not candidates:
        raise ValueError("At least one candidate is required")

    limits = policy["limits"]
    if len(candidates) > min(
        limits["max_added_nodes"], limits["max_repair_actions"]
    ):
        raise ValueError("Too many node-addition actions")

    job = evidence["job"]
    isolation_key = policy["experiment_label_key"]
    for task in job["spec"]["tasks"]:
        selector = task["template"]["spec"].get("nodeSelector", {})
        if selector.get(isolation_key) != experiment:
            raise ValueError("Job template lacks matching experiment isolation")

    uid = job["metadata"]["uid"]
    namespace = job["metadata"]["namespace"]
    for pod in evidence["pods"]["items"]:
        meta = pod["metadata"]
        owned = (
            meta.get("namespace") == namespace
            and any(
                owner.get("uid") == uid
                for owner in meta.get("ownerReferences", [])
            )
        )
        if owned:
            selector = pod["spec"].get("nodeSelector", {})
            if selector.get(isolation_key) != experiment:
                raise ValueError("Observed job pod lacks experiment isolation")

    model = deepcopy(evidence)
    names = {node["metadata"]["name"] for node in model["nodes"]["items"]}
    pod_names = {
        (pod["metadata"]["namespace"], pod["metadata"]["name"])
        for pod in model["pods"]["items"]
    }
    total_cpu = 0
    total_memory = 0

    for candidate in candidates:
        node = candidate["hypothetical_node"]
        name = node["metadata"]["name"]
        labels = node["metadata"]["labels"]
        selectors = {
            key: value for key, value in labels.items()
            if key not in ("kubernetes.io/hostname", "kubernetes.io/os")
        }

        # Rebuild from validated fields to reject altered node definitions,
        # missing fault taints, or inconsistent capacity.
        rebuilt = build_node_candidate(
            policy, experiment, name,
            candidate["expected_workload_capacity"],
            candidate["system_overhead"],
            selectors, active_taints,
        )
        if candidate != rebuilt:
            raise ValueError("Candidate does not match its validated definition")
        if name in names:
            raise ValueError(f"Node name collision: {name}")
        names.add(name)

        workload = candidate["expected_workload_capacity"]
        overhead = candidate["system_overhead"]
        if overhead["pods"] == 0 and (
            overhead["cpu_m"] or overhead["memory_bytes"]
        ):
            raise ValueError("Nonzero overhead needs reserved pod slots")
        total_cpu += workload["cpu_m"] + overhead["cpu_m"]
        total_memory += workload["memory_bytes"] + overhead["memory_bytes"]
        if total_cpu > limits["max_total_added_cpu_m"]:
            raise ValueError("Total added CPU exceeds policy")
        if total_memory > limits["max_total_added_memory_bytes"]:
            raise ValueError("Total added memory exceeds policy")

        model["nodes"]["items"].append(deepcopy(node))

        # Synthetic accounting records only; never submit these pods.
        for index in range(overhead["pods"]):
            pod_name = f"{name}-overhead-{index}"
            identity = ("recovery-model", pod_name)
            if identity in pod_names:
                raise ValueError("Synthetic overhead pod name collision")
            pod_names.add(identity)
            requests = {
                "cpu": f"{overhead['cpu_m'] if index == 0 else 0}m",
                "memory": str(overhead["memory_bytes"] if index == 0 else 0),
            }
            model["pods"]["items"].append({
                "metadata": {
                    "namespace": "recovery-model", "name": pod_name,
                },
                "spec": {
                    "nodeName": name,
                    "containers": [{
                        "name": "overhead", "resources": {"requests": requests},
                    }],
                },
                "status": {"phase": "Running"},
            })

    return {
        "mode": "simulation_only",
        "actions": deepcopy(candidates),
        "analysis": analyze_job(model),
        "added_capacity": {
            "nodes": len(candidates),
            "cpu_m": total_cpu,
            "memory_bytes": total_memory,
        },
        "limitations": [
            "Overhead and active-taint inputs require trusted experiment records",
            "Budgets here cover this proposal; cumulative execution budgets remain required",
            "Predicted placement is not observed recovery",
        ],
    }
