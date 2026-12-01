"""Tests for mapping Volcano job replicas."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from volcano_job_adapter import map_job_replicas


class VolcanoJobAdapterTests(unittest.TestCase):
    def setUp(self):
        self.template = {"spec": {"containers": [{
            "name": "worker",
            "resources": {"requests": {"cpu": "1"}},
        }]}}
        self.evidence = {
            "job": {
                "apiVersion": "batch.volcano.sh/v1alpha1",
                "kind": "Job",
                "metadata": {
                    "name": "example", "namespace": "test", "uid": "job-uid",
                },
                "spec": {
                    "minAvailable": 1,
                    "tasks": [{
                        "name": "worker", "replicas": 1, "minAvailable": 1,
                        "template": copy.deepcopy(self.template),
                    }],
                },
            },
            "pods": {"items": []},
        }

    def make_pod(self, index=0, phase="Pending", assigned=False):
        value = copy.deepcopy(self.template)
        value["metadata"] = {
            "name": f"example-worker-{index}",
            "namespace": "test",
            "ownerReferences": [{"uid": "job-uid"}],
            "labels": {
                "volcano.sh/task-spec": "worker",
                "volcano.sh/task-index": str(index),
            },
        }
        value["status"] = {"phase": phase}
        if assigned:
            value["spec"]["nodeName"] = "node-a"
        return value

    def test_waiting_pod_uses_observed_spec(self):
        value = self.make_pod()
        value["spec"]["containers"][0]["resources"]["requests"]["cpu"] = "2"
        self.evidence["pods"]["items"] = [value]
        result = map_job_replicas(self.evidence)
        record = result["replicas"][0]
        self.assertEqual(record["state"], "waiting")
        self.assertEqual(
            record["requirement"]["spec"]["containers"][0]
            ["resources"]["requests"]["cpu"], "2"
        )

    def test_assigned_pod_is_not_requested_again(self):
        self.evidence["pods"]["items"] = [self.make_pod(assigned=True)]
        record = map_job_replicas(self.evidence)["replicas"][0]
        self.assertEqual(record["state"], "assigned")
        self.assertEqual(record["node"], "node-a")
        self.assertIsNone(record["requirement"])

    def test_completed_pod_is_not_requested_again(self):
        self.evidence["pods"]["items"] = [
            self.make_pod(phase="Succeeded", assigned=True)
        ]
        record = map_job_replicas(self.evidence)["replicas"][0]
        self.assertEqual(record["state"], "completed")
        self.assertIsNone(record["requirement"])

    def test_missing_replica_uses_provisional_template_copy(self):
        result = map_job_replicas(self.evidence)
        self.assertTrue(result["template_requirements_are_provisional"])
        record = result["replicas"][0]
        self.assertEqual(record["state"], "missing")
        record["requirement"]["spec"]["containers"][0]["name"] = "changed"
        original = self.evidence["job"]["spec"]["tasks"][0]["template"]
        self.assertEqual(original["spec"]["containers"][0]["name"], "worker")

    def test_unrelated_uid_or_namespace_is_ignored(self):
        other_uid = self.make_pod()
        other_uid["metadata"]["ownerReferences"][0]["uid"] = "old-job-uid"
        other_namespace = self.make_pod()
        other_namespace["metadata"]["namespace"] = "elsewhere"
        self.evidence["pods"]["items"] = [other_uid, other_namespace]
        self.assertEqual(map_job_replicas(self.evidence)["counts"]["missing"], 1)

    def test_duplicate_replica_is_rejected(self):
        self.evidence["pods"]["items"] = [self.make_pod(), self.make_pod()]
        with self.assertRaisesRegex(ValueError, "Multiple pods"):
            map_job_replicas(self.evidence)

    def test_conflicting_task_metadata_is_rejected(self):
        value = self.make_pod()
        value["metadata"]["annotations"] = {"volcano.sh/task-index": "1"}
        self.evidence["pods"]["items"] = [value]
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            map_job_replicas(self.evidence)

    def test_invalid_replica_index_is_rejected(self):
        self.evidence["pods"]["items"] = [self.make_pod(index=2)]
        with self.assertRaisesRegex(ValueError, "outside"):
            map_job_replicas(self.evidence)

    def test_failed_and_terminating_pods_are_rejected(self):
        failed = self.make_pod(phase="Failed")
        terminating = self.make_pod()
        terminating["metadata"]["deletionTimestamp"] = "2026-12-01T00:00:00Z"
        for value in (failed, terminating):
            with self.subTest(pod=value):
                self.evidence["pods"]["items"] = [value]
                with self.assertRaises(ValueError):
                    map_job_replicas(self.evidence)

    def test_job_and_task_minimums_are_preserved(self):
        spec = self.evidence["job"]["spec"]
        spec["tasks"][0]["replicas"] = 3
        spec["tasks"][0]["minAvailable"] = 2
        spec["minAvailable"] = 2
        result = map_job_replicas(self.evidence)
        self.assertEqual(result["total_replicas"], 3)
        self.assertEqual(result["job_min_available"], 2)
        self.assertEqual(result["task_min_available"], {"worker": 2})


if __name__ == "__main__":
    unittest.main()
