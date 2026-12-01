"""Tests for planner policy and simulated-node candidates."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from recovery_policy import load_policy, validate_policy
from recovery_candidates import build_node_candidate


class RecoveryCandidateTests(unittest.TestCase):
    def setUp(self):
        self.policy = load_policy()
        self.args = {
            "policy": self.policy,
            "experiment": "demo",
            "node_name": "recovery-demo-0",
            "workload": {
                "cpu_m": 16000, "memory_bytes": 32 * 1024**2, "pods": 1,
            },
            "overhead": {
                "cpu_m": 100, "memory_bytes": 50 * 1024**2, "pods": 2,
            },
            "selector_labels": {"type": "kwok"},
            "active_taints": [],
        }

    def test_overhead_is_included_in_candidate_capacity(self):
        result = build_node_candidate(**self.args)
        capacity = result["hypothetical_node"]["status"]["allocatable"]
        self.assertEqual(capacity, {
            "cpu": "16100m",
            "memory": str(82 * 1024**2),
            "pods": "3",
        })

    def test_active_and_simulation_taints_are_preserved(self):
        fault = deepcopy(self.policy["removable_taints"][0])
        self.args["active_taints"] = [fault]
        result = build_node_candidate(**self.args)
        taints = result["hypothetical_node"]["spec"]["taints"]
        self.assertIn(fault, taints)
        self.assertIn(self.policy["required_simulation_taint"], taints)

    def test_overhead_can_push_node_over_limit(self):
        self.args["workload"]["cpu_m"] = 32000
        with self.assertRaisesRegex(ValueError, "capacity"):
            build_node_candidate(**self.args)

    def test_unapproved_selector_is_rejected(self):
        self.args["selector_labels"] = {"accelerator": "gpu"}
        with self.assertRaisesRegex(ValueError, "selector"):
            build_node_candidate(**self.args)

    def test_cross_experiment_selector_is_rejected(self):
        key = self.policy["experiment_label_key"]
        self.args["selector_labels"] = {key: "another-experiment"}
        with self.assertRaisesRegex(ValueError, "another experiment"):
            build_node_candidate(**self.args)

    def test_unapproved_active_taint_is_rejected(self):
        self.args["active_taints"] = [{
            "key": "node-role.kubernetes.io/control-plane",
            "value": "", "effect": "NoSchedule",
        }]
        with self.assertRaisesRegex(ValueError, "taint"):
            build_node_candidate(**self.args)

    def test_node_name_must_belong_to_experiment(self):
        self.args["node_name"] = "unrelated-node"
        with self.assertRaisesRegex(ValueError, "prefix"):
            build_node_candidate(**self.args)

    def test_inputs_are_not_modified(self):
        before = deepcopy(self.args)
        result = build_node_candidate(**self.args)
        self.assertEqual(self.args, before)
        result["system_overhead"]["cpu_m"] = 999
        self.assertEqual(self.args["overhead"]["cpu_m"], 100)

    def test_unsafe_policy_changes_are_rejected(self):
        for field, value in (
            ("context", "another-cluster"),
            ("mode", "execute"),
            ("require_recorded_taint_ownership", False),
        ):
            with self.subTest(field=field):
                changed = deepcopy(self.policy)
                changed[field] = value
                with self.assertRaises(ValueError):
                    validate_policy(changed)

    def test_excessive_and_boolean_limits_are_rejected(self):
        for value in (100, True, 0):
            with self.subTest(value=value):
                changed = deepcopy(self.policy)
                changed["limits"]["max_added_nodes"] = value
                with self.assertRaises(ValueError):
                    validate_policy(changed)

    def test_duplicate_json_keys_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "policy.json"
            path.write_text('{"mode":"plan_only","mode":"execute"}')
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                load_policy(path)


if __name__ == "__main__":
    unittest.main()
