"""Tests for Kubernetes admission defaults in placement checks."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from node_eligibility import check_node


class AdmissionDefaultTests(unittest.TestCase):
    def setUp(self):
        self.pod = {"spec": {
            "containers": [{
                "name": "worker",
                "resources": {"requests": {"cpu": "100m"}},
            }],
            "volumes": [{
                "name": "api-access",
                "projected": {"sources": [
                    {"serviceAccountToken": {"path": "token"}},
                    {"configMap": {"name": "kube-root-ca.crt"}},
                    {"downwardAPI": {"items": []}},
                ]},
            }],
            "tolerations": [
                {
                    "key": key,
                    "operator": "Exists",
                    "effect": "NoExecute",
                    "tolerationSeconds": 300,
                }
                for key in (
                    "node.kubernetes.io/not-ready",
                    "node.kubernetes.io/unreachable",
                )
            ],
        }}
        self.node = {
            "metadata": {"name": "node-a", "labels": {}},
            "spec": {},
            "status": {"conditions": [{"type": "Ready", "status": "True"}]},
        }
        self.available = {
            "cpu_m": 1000, "memory_bytes": 1024**3, "pods": 10,
        }

    def check(self):
        return check_node(self.pod, self.node, self.available)

    def test_normal_admission_defaults_are_accepted(self):
        self.assertTrue(self.check()["fits_supported_checks"])

    def test_temporary_toleration_does_not_allow_unhealthy_placement(self):
        self.node["status"]["conditions"][0]["status"] = "False"
        self.node["spec"]["taints"] = [{
            "key": "node.kubernetes.io/not-ready",
            "effect": "NoExecute",
        }]
        causes = {item["cause"] for item in self.check()["blockers"]}
        self.assertIn("node_not_ready", causes)
        self.assertIn("untolerated_taint", causes)

    def test_persistent_volume_claim_is_rejected(self):
        self.pod["spec"]["volumes"] = [{
            "name": "data",
            "persistentVolumeClaim": {"claimName": "data"},
        }]
        with self.assertRaises(ValueError):
            self.check()

    def test_unknown_projected_source_is_rejected(self):
        self.pod["spec"]["volumes"][0]["projected"]["sources"] = [
            {"unsupportedSource": {}}
        ]
        with self.assertRaises(ValueError):
            self.check()

    def test_nonstandard_temporary_toleration_is_rejected(self):
        self.pod["spec"]["tolerations"][0]["tolerationSeconds"] = 60
        with self.assertRaises(ValueError):
            self.check()


if __name__ == "__main__":
    unittest.main()
