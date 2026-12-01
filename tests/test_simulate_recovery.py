"""Offline tests for hypothetical recovery additions."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from test_analyze_recovery_job import fixture
from recovery_policy import load_policy
from recovery_candidates import build_node_candidate
from simulate_recovery import simulate_additions


class RecoverySimulationTests(unittest.TestCase):
    def setUp(self):
        self.policy = load_policy()
        self.evidence = fixture(replicas=1, minimum=1, capacity="2")
        self.evidence["context"] = self.policy["context"]
        self.selector = {
            "type": "kwok",
            self.policy["experiment_label_key"]: "demo",
        }
        spec = self.evidence["job"]["spec"]["tasks"][0]["template"]["spec"]
        spec["nodeSelector"] = deepcopy(self.selector)
        spec["containers"][0]["resources"]["requests"]["cpu"] = "16"
        spec["tolerations"] = [
            deepcopy(self.policy["required_simulation_taint"])
        ]
        self.evidence["pods"]["items"][0]["spec"] = deepcopy(spec)
        self.evidence["nodes"]["items"][0]["metadata"]["labels"] = deepcopy(
            self.selector
        )

    def candidate(self, cpu=16000, taints=None, name="recovery-demo-0"):
        return build_node_candidate(
            self.policy, "demo", name,
            {"cpu_m": cpu, "memory_bytes": 32 * 1024**2, "pods": 1},
            {"cpu_m": 100, "memory_bytes": 50 * 1024**2, "pods": 2},
            self.selector, taints or [],
        )

    def simulate(self, candidate=None, taints=None):
        if candidate is None:
            candidate = self.candidate()
        return simulate_additions(
            self.evidence, [candidate], self.policy, "demo", taints or []
        )

    def test_capacity_addition_enables_placement(self):
        result = self.simulate()
        self.assertEqual(result["analysis"]["all_remaining"]["status"], "feasible")
        self.assertEqual(result["added_capacity"]["cpu_m"], 16100)

    def test_overhead_is_reserved(self):
        # Total node CPU is 16000m, but only 15900m is usable by the job.
        result = self.simulate(self.candidate(cpu=15900))
        self.assertEqual(result["analysis"]["all_remaining"]["status"], "infeasible")

    def test_active_taint_still_blocks(self):
        fault = deepcopy(self.policy["removable_taints"][0])
        result = self.simulate(self.candidate(taints=[fault]), [fault])
        self.assertEqual(result["analysis"]["all_remaining"]["status"], "infeasible")

    def test_omitted_active_taint_is_rejected(self):
        fault = deepcopy(self.policy["removable_taints"][0])
        with self.assertRaisesRegex(ValueError, "validated definition"):
            self.simulate(self.candidate(), [fault])

    def test_modified_capacity_is_rejected(self):
        candidate = self.candidate()
        candidate["hypothetical_node"]["status"]["allocatable"]["cpu"] = "999"
        with self.assertRaisesRegex(ValueError, "validated definition"):
            self.simulate(candidate)

    def test_node_name_collision_is_rejected(self):
        self.evidence["nodes"]["items"][0]["metadata"]["name"] = "recovery-demo-0"
        with self.assertRaisesRegex(ValueError, "collision"):
            self.simulate()

    def test_wrong_context_is_rejected(self):
        self.evidence["context"] = "another-cluster"
        with self.assertRaisesRegex(ValueError, "context"):
            self.simulate()

    def test_missing_job_or_pod_isolation_is_rejected(self):
        for target in ("template", "pod"):
            with self.subTest(target=target):
                evidence = deepcopy(self.evidence)
                if target == "template":
                    spec = evidence["job"]["spec"]["tasks"][0]["template"]["spec"]
                else:
                    spec = evidence["pods"]["items"][0]["spec"]
                spec["nodeSelector"].pop(self.policy["experiment_label_key"])
                with self.assertRaisesRegex(ValueError, "isolation"):
                    simulate_additions(
                        evidence, [self.candidate()], self.policy, "demo", []
                    )

    def test_node_count_limit_is_enforced(self):
        candidates = [
            self.candidate(name=f"recovery-demo-{i}") for i in range(4)
        ]
        with self.assertRaisesRegex(ValueError, "Too many"):
            simulate_additions(
                self.evidence, candidates, self.policy, "demo", []
            )

    def test_total_cpu_limit_is_enforced(self):
        self.policy["limits"]["max_total_added_cpu_m"] = 20000
        candidates = [
            self.candidate(name=f"recovery-demo-{i}") for i in range(2)
        ]
        with self.assertRaisesRegex(ValueError, "Total added CPU"):
            simulate_additions(
                self.evidence, candidates, self.policy, "demo", []
            )

    def test_input_evidence_is_unchanged(self):
        before = deepcopy(self.evidence)
        self.simulate()
        self.assertEqual(self.evidence, before)


if __name__ == "__main__":
    unittest.main()
