"""Build hypothetical simulated-node additions; no cluster calls."""
from copy import deepcopy
import re

from recovery_policy import validate_policy

RESOURCE_KEYS = {"cpu_m", "memory_bytes", "pods"}


def validate_resources(values, label):
    if not isinstance(values, dict) or set(values) != RESOURCE_KEYS:
        raise ValueError(f"{label} must contain CPU, memory and pod slots")
    for key, value in values.items():
        if type(value) is not int or value < 0:
            raise ValueError(f"Invalid {label} value: {key}")


def build_node_candidate(policy, experiment, node_name, workload,
                         overhead, selector_labels, active_taints):
    """Return a hypothetical node and explicit overhead reservation.

    overhead and active_taints must come from the experiment environment.
    This function validates their shape, not their provenance or accuracy.
    Total plan budgets and name collisions are checked by the planner later.
    """
    validate_policy(policy)
    if not isinstance(experiment, str) or not re.fullmatch(
        r"[a-z0-9](?:[a-z0-9-]{0,28}[a-z0-9])?", experiment
    ):
        raise ValueError("Invalid experiment identifier")
    if (
        not isinstance(node_name, str)
        or len(node_name) > 63
        or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", node_name)
        or not node_name.startswith(f"recovery-{experiment}-")
    ):
        raise ValueError("Node name must use the experiment recovery prefix")

    validate_resources(workload, "workload")
    validate_resources(overhead, "overhead")
    if workload["pods"] < 1:
        raise ValueError("A node candidate must support at least one workload pod")

    labels = {
        "type": "kwok",
        "kubernetes.io/hostname": node_name,
        "kubernetes.io/os": "linux",
        policy["experiment_label_key"]: experiment,
    }
    for key, value in selector_labels.items():
        if key == policy["experiment_label_key"]:
            if value != experiment:
                raise ValueError("Selector refers to another experiment")
        elif value not in policy["allowed_synthetic_labels"].get(key, []):
            raise ValueError(f"Unsupported synthetic selector: {key}={value}")
        labels[key] = value

    taints = [deepcopy(policy["required_simulation_taint"])]
    for taint in active_taints:
        if taint not in policy["removable_taints"]:
            raise ValueError("Unsupported active experiment taint")
        if taint not in taints:
            taints.append(deepcopy(taint))

    total = {
        key: workload[key] + overhead[key] for key in RESOURCE_KEYS
    }
    ceilings = {
        "cpu_m": policy["limits"]["max_cpu_m_per_node"],
        "memory_bytes": policy["limits"]["max_memory_bytes_per_node"],
        "pods": policy["limits"]["max_pod_slots_per_node"],
    }
    for key in RESOURCE_KEYS:
        if total[key] <= 0 or total[key] > ceilings[key]:
            raise ValueError(f"Candidate exceeds supported capacity: {key}")

    capacity = {
        "cpu": f"{total['cpu_m']}m",
        "memory": str(total["memory_bytes"]),
        "pods": str(total["pods"]),
    }
    node = {
        "apiVersion": "v1",
        "kind": "Node",
        "metadata": {
            "name": node_name,
            "labels": labels,
            "annotations": {"kwok.x-k8s.io/node": "fake"},
        },
        "spec": {"taints": taints},
        "status": {
            "capacity": deepcopy(capacity),
            "allocatable": deepcopy(capacity),
            "addresses": [{"type": "Hostname", "address": node_name}],
            "conditions": [{"type": "Ready", "status": "True"}],
        },
    }
    return {
        "action": "add_simulated_node",
        "experiment": experiment,
        "hypothetical_node": node,
        "system_overhead": deepcopy(overhead),
        "expected_workload_capacity": deepcopy(workload),
        "assumptions": [
            "Node readiness is assumed for simulation and must be observed later",
            "System overhead estimate must be verified for this node configuration",
        ],
    }
