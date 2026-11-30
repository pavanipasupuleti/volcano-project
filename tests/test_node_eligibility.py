"""Tests for supported node eligibility checks."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from node_eligibility import check_node


class NodeEligibilityTests(unittest.TestCase):
    def setUp(self):
        self.pod = {"spec": {
            "nodeSelector": {"type": "kwok"},
            "containers": [{
                "name": "worker",
                "resources": {"requests": {"cpu": "1", "memory": "32Mi"}},
            }],
        }}
        self.node = {
            "metadata": {"name": "node-a", "labels": {"type": "kwok"}},
            "spec": {},
            "status": {"conditions": [{"type": "Ready", "status": "True"}]},
        }
        self.available = {
            "cpu_m": 3900, "memory_bytes": 8 * 1024**3, "pods": 108,
        }
        self.taint = {
            "key": "injected/fault", "value": "true", "effect": "NoSchedule",
        }

    def check(self):
        return check_node(self.pod, self.node, self.available)

    def causes(self):
        return {item["cause"] for item in self.check()["blockers"]}

    def test_eligible_node_passes(self):
        self.assertTrue(self.check()["fits_supported_checks"])

    def test_all_mixed_blockers_are_reported(self):
        self.pod["spec"]["nodeSelector"] = {"disktype": "ssd"}
        self.pod["spec"]["containers"][0]["resources"]["requests"]["cpu"] = "16"
        self.node["spec"]["taints"] = [self.taint]
        self.assertEqual(self.causes(), {
            "node_selector_mismatch", "untolerated_taint", "insufficient_cpu",
        })

    def test_matching_equal_toleration_passes(self):
        self.node["spec"]["taints"] = [self.taint]
        self.pod["spec"]["tolerations"] = [dict(self.taint)]
        self.assertTrue(self.check()["fits_supported_checks"])

    def test_wrong_toleration_value_or_effect_blocks(self):
        self.node["spec"]["taints"] = [self.taint]
        for field, value in (("value", "false"), ("effect", "NoExecute")):
            with self.subTest(field=field):
                item = dict(self.taint)
                item[field] = value
                self.pod["spec"]["tolerations"] = [item]
                self.assertIn("untolerated_taint", self.causes())

    def test_exists_tolerations(self):
        self.node["spec"]["taints"] = [self.taint]
        for item in (
            {"key": "injected/fault", "operator": "Exists"},
            {"operator": "Exists"},
        ):
            with self.subTest(item=item):
                self.pod["spec"]["tolerations"] = [item]
                self.assertTrue(self.check()["fits_supported_checks"])

    def test_soft_taint_is_a_preference(self):
        self.node["spec"]["taints"] = [
            dict(self.taint, effect="PreferNoSchedule")
        ]
        result = self.check()
        self.assertTrue(result["fits_supported_checks"])
        self.assertEqual(len(result["preferences"]), 1)

    def test_noexecute_taint_blocks_without_toleration(self):
        self.node["spec"]["taints"] = [dict(self.taint, effect="NoExecute")]
        self.assertIn("untolerated_taint", self.causes())

    def test_readiness_cordon_and_deletion_are_reported(self):
        self.node["status"]["conditions"] = []
        self.node["spec"]["unschedulable"] = True
        self.node["metadata"]["deletionTimestamp"] = "2026-11-30T00:00:00Z"
        self.assertEqual(self.causes(), {
            "node_not_ready", "node_unschedulable", "node_deleting",
        })

    def test_memory_and_pod_slot_shortages(self):
        self.available["memory_bytes"] = 1
        self.available["pods"] = 0
        self.assertEqual(self.causes(), {
            "insufficient_memory", "insufficient_pod_slots",
        })

    def test_exact_resource_fit_passes(self):
        self.available = {
            "cpu_m": 1000, "memory_bytes": 32 * 1024**2, "pods": 1,
        }
        self.assertTrue(self.check()["fits_supported_checks"])

    def test_unsupported_placement_settings_are_rejected(self):
        for field, value in (
            ("affinity", {"nodeAffinity": {}}),
            ("volumes", [{"name": "data"}]),
            ("nodeName", "node-a"),
            ("runtimeClassName", "special-runtime"),
        ):
            with self.subTest(field=field):
                candidate = copy.deepcopy(self.pod)
                candidate["spec"][field] = value
                with self.assertRaises(ValueError):
                    check_node(candidate, self.node, self.available)

    def test_time_limited_toleration_is_rejected(self):
        self.pod["spec"]["tolerations"] = [{
            "operator": "Exists", "effect": "NoExecute",
            "tolerationSeconds": 30,
        }]
        with self.assertRaises(ValueError):
            self.check()


if __name__ == "__main__":
    unittest.main()
