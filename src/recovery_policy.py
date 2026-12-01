"""Load and validate the supported recovery-planner policy."""
import json
from pathlib import Path

from config import PROJECT_ROOT

DEFAULT_POLICY_PATH = PROJECT_ROOT / "deploy" / "recovery-policy.json"

LIMIT_CEILINGS = {
    "max_added_nodes": 3,
    "max_cpu_m_per_node": 32000,
    "max_memory_bytes_per_node": 128 * 1024**3,
    "max_pod_slots_per_node": 110,
    "max_total_added_cpu_m": 96000,
    "max_total_added_memory_bytes": 384 * 1024**3,
    "max_repair_actions": 6,
    "observation_timeout_seconds": 30,
    "recovery_timeout_seconds": 300,
    "max_candidate_plans": 100,
    "planning_timeout_seconds": 10,
}

EXPECTED_LABELS = {
    "type": ["kwok"],
    "disktype": ["ssd"],
    "zone": ["far-away"],
}

EXPECTED_TAINTS = [
    {"key": "injected/fault", "value": "true", "effect": "NoSchedule"},
    {"key": "injected/maintenance", "value": "true", "effect": "NoSchedule"},
]


def validate_policy(policy):
    required = {
        "schema_version", "context", "mode", "target", "limits",
        "allowed_actions", "allowed_synthetic_labels", "removable_taints",
        "required_simulation_taint", "experiment_label_key",
        "require_recorded_taint_ownership", "preserve_workload_spec",
        "inherit_active_experiment_taints",
        "require_system_pod_overhead_estimate",
    }
    if not isinstance(policy, dict) or set(policy) != required:
        raise ValueError("Policy fields do not match the supported schema")

    if type(policy["schema_version"]) is not int or policy["schema_version"] != 1:
        raise ValueError("Unsupported policy schema version")
    fixed = {
        "context": "kind-volcano-project",
        "mode": "plan_only",
        "target": "all_remaining_replicas",
        "experiment_label_key": "recovery.volcano-project/experiment",
    }
    for key, expected in fixed.items():
        if policy[key] != expected:
            raise ValueError(f"Unsupported policy setting: {key}")

    for key in (
        "require_recorded_taint_ownership", "preserve_workload_spec",
        "inherit_active_experiment_taints",
        "require_system_pod_overhead_estimate",
    ):
        if policy[key] is not True:
            raise ValueError(f"Required policy restriction disabled: {key}")

    limits = policy["limits"]
    if not isinstance(limits, dict) or set(limits) != set(LIMIT_CEILINGS):
        raise ValueError("Missing or unsupported limit fields")
    for key, ceiling in LIMIT_CEILINGS.items():
        value = limits[key]
        if type(value) is not int or not 0 < value <= ceiling:
            raise ValueError(f"Invalid or excessive limit: {key}")

    if policy["allowed_actions"] != [
        "add_simulated_node", "remove_owned_test_taint"
    ]:
        raise ValueError("Unsupported action allowlist")
    if policy["allowed_synthetic_labels"] != EXPECTED_LABELS:
        raise ValueError("Unsupported synthetic label allowlist")
    if policy["removable_taints"] != EXPECTED_TAINTS:
        raise ValueError("Unsupported removable taint allowlist")
    if policy["required_simulation_taint"] != {
        "key": "kwok.x-k8s.io/node", "value": "fake", "effect": "NoSchedule"
    }:
        raise ValueError("Required simulation taint changed")


def reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate policy key: {key}")
        result[key] = value
    return result


def load_policy(path=DEFAULT_POLICY_PATH):
    policy = json.loads(
        Path(path).read_text(), object_pairs_hook=reject_duplicate_keys
    )
    validate_policy(policy)
    return policy
