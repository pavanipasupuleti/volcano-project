"""Tests for read-only recovery evidence collection."""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import collect_recovery_evidence as collector
from kube import KubectlError


class RecoveryEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.nodes = {"items": [{"metadata": {"name": "node-a"}}]}
        self.pods = {"items": []}
        self.job = {
            "metadata": {"uid": "job-uid", "generation": 1},
            "spec": {"minAvailable": 1},
        }

    def test_cluster_collection_is_explicitly_scoped_and_read_only(self):
        with patch.object(
            collector, "kubectl_json",
            side_effect=[self.nodes, self.pods],
        ) as api:
            result = collector.collect()

        self.assertIsNone(result["job"])
        self.assertFalse(result["atomic_snapshot"])
        self.assertEqual(result["nodes"], self.nodes)
        self.assertEqual(result["pods"], self.pods)
        self.assertEqual(api.call_count, 2)
        for call in api.call_args_list:
            self.assertEqual(call.args[0], "get")
            self.assertIn("--request-timeout=20s", call.args)
            self.assertEqual(
                call.kwargs["scope"].context, "kind-volcano-project")
            self.assertEqual(call.kwargs["scope"].namespace, "default")
        self.assertTrue(api.call_args_list[0].kwargs["cluster_scoped"])
        self.assertFalse(api.call_args_list[0].kwargs["all_namespaces"])
        self.assertTrue(api.call_args_list[1].kwargs["all_namespaces"])
        self.assertFalse(api.call_args_list[1].kwargs["cluster_scoped"])

    def test_job_read_uses_requested_namespace(self):
        with patch.object(
            collector, "kubectl_json",
            side_effect=[self.job, self.nodes, self.pods, self.job],
        ) as api:
            result = collector.collect("recovery-test", "sample-job")

        self.assertEqual(result["job"], self.job)
        for index in (0, 3):
            call = api.call_args_list[index]
            self.assertEqual(
                call.args,
                ("get", "jobs.batch.volcano.sh", "sample-job",
                 "--request-timeout=20s"),
            )
            self.assertEqual(call.kwargs["scope"].namespace, "recovery-test")
            self.assertEqual(
                call.kwargs["scope"].context, "kind-volcano-project")
            self.assertFalse(call.kwargs["cluster_scoped"])
            self.assertFalse(call.kwargs["all_namespaces"])

    def test_changed_or_recreated_job_is_rejected(self):
        for change in ("uid", "generation", "spec"):
            with self.subTest(change=change):
                changed = copy.deepcopy(self.job)
                if change == "uid":
                    changed["metadata"]["uid"] = "replacement-uid"
                elif change == "generation":
                    changed["metadata"]["generation"] = 2
                else:
                    changed["spec"]["minAvailable"] = 2

                with patch.object(
                    collector, "kubectl_json",
                    side_effect=[self.job, self.nodes, self.pods, changed],
                ):
                    with self.assertRaisesRegex(ValueError, "Job changed"):
                        collector.collect("recovery-test", "sample-job")

    def test_status_only_job_update_is_accepted(self):
        updated = copy.deepcopy(self.job)
        updated["metadata"]["resourceVersion"] = "new-version"
        updated["status"] = {"state": {"phase": "Pending"}}
        with patch.object(
            collector, "kubectl_json",
            side_effect=[self.job, self.nodes, self.pods, updated],
        ):
            result = collector.collect("recovery-test", "sample-job")
        self.assertEqual(result["job"], updated)

    def test_malformed_resource_lists_are_rejected(self):
        for responses in (
            [{}, self.pods],
            [self.nodes, {"items": None}],
        ):
            with self.subTest(responses=responses):
                with patch.object(
                    collector, "kubectl_json", side_effect=responses
                ):
                    with self.assertRaises(ValueError):
                        collector.collect()

    def test_api_failure_is_not_treated_as_empty_evidence(self):
        with patch.object(
            collector, "kubectl_json",
            side_effect=KubectlError("API unavailable"),
        ):
            with self.assertRaises(KubectlError):
                collector.collect()


if __name__ == "__main__":
    unittest.main()
