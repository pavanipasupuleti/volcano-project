"""Integration tests for job-level placement analysis."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from analyze_recovery_job import analyze_job


def fixture(replicas=2, minimum=2, capacity="2"):
    template = {"spec": {
        "containers": [{
            "name": "worker",
            "resources": {"requests": {"cpu": "1"}},
        }],
    }}
    job = {
        "apiVersion": "batch.volcano.sh/v1alpha1",
        "kind": "Job",
        "metadata": {"name": "job", "namespace": "test", "uid": "job-uid"},
        "spec": {
            "minAvailable": minimum,
            "tasks": [{
                "name": "worker", "replicas": replicas,
                "minAvailable": minimum, "template": template,
            }],
        },
    }
    node = {
        "metadata": {"name": "node-a", "labels": {}},
        "spec": {},
        "status": {
            "allocatable": {"cpu": capacity, "memory": "8Gi", "pods": "110"},
            "conditions": [{"type": "Ready", "status": "True"}],
        },
    }
    pods = []
    for index in range(replicas):
        pod = deepcopy(template)
        pod["metadata"] = {
            "name": f"job-worker-{index}", "namespace": "test",
            "ownerReferences": [{"uid": "job-uid"}],
            "labels": {
                "volcano.sh/task-spec": "worker",
                "volcano.sh/task-index": str(index),
            },
        }
        pod["status"] = {"phase": "Pending"}
        pods.append(pod)
    return {"job": job, "nodes": {"items": [node]}, "pods": {"items": pods}}


class JobAnalysisTests(unittest.TestCase):
    def test_all_waiting_replicas_fit(self):
        result = analyze_job(fixture())
        self.assertEqual(result["all_remaining"]["status"], "feasible")
        self.assertEqual(result["minimum_group"]["status"], "feasible")
        self.assertEqual(len(result["all_remaining"]["placements"]), 2)

    def test_assigned_replica_is_not_double_counted(self):
        evidence = fixture()
        assigned = evidence["pods"]["items"][0]
        assigned["spec"]["nodeName"] = "node-a"
        assigned["status"]["phase"] = "Running"
        result = analyze_job(evidence)
        self.assertEqual(result["counts"]["assigned"], 1)
        self.assertEqual(result["all_remaining"]["status"], "feasible")
        placements = result["all_remaining"]["placements"]
        self.assertEqual(len(placements), 1)
        self.assertEqual(placements[0]["replica_index"], 1)

    def test_minimum_can_fit_when_all_replicas_cannot(self):
        result = analyze_job(fixture(replicas=3, minimum=2, capacity="2"))
        self.assertEqual(result["all_remaining"]["status"], "infeasible")
        self.assertEqual(result["minimum_group"]["status"], "feasible")
        self.assertEqual(len(result["minimum_group"]["placements"]), 2)

    def test_existing_assignments_can_meet_minimum(self):
        evidence = fixture(replicas=2, minimum=1, capacity="1")
        evidence["pods"]["items"][0]["spec"]["nodeName"] = "node-a"
        result = analyze_job(evidence)
        self.assertEqual(result["all_remaining"]["status"], "infeasible")
        self.assertEqual(result["minimum_group"]["status"], "feasible")
        self.assertEqual(result["minimum_group"]["placements"], [])

    def test_missing_replica_is_explicitly_provisional(self):
        evidence = fixture()
        evidence["pods"]["items"].pop()
        result = analyze_job(evidence)
        self.assertTrue(result["uses_provisional_templates"])
        self.assertEqual(result["counts"]["missing"], 1)
        self.assertEqual(result["all_remaining"]["status"], "feasible")

    def test_unhealthy_existing_assignment_returns_unknown(self):
        evidence = fixture()
        evidence["pods"]["items"][0]["spec"]["nodeName"] = "node-a"
        evidence["nodes"]["items"][0]["status"]["conditions"][0]["status"] = "False"
        result = analyze_job(evidence)
        self.assertEqual(result["all_remaining"]["status"], "unknown")
        self.assertEqual(result["minimum_group"]["status"], "unknown")

    def test_completed_replica_keeps_gang_interpretation_unknown(self):
        evidence = fixture()
        evidence["pods"]["items"][0]["status"]["phase"] = "Succeeded"
        result = analyze_job(evidence)
        self.assertEqual(result["counts"]["completed"], 1)
        self.assertEqual(result["minimum_group"]["status"], "unknown")

    def test_task_minimum_prevents_using_only_another_task(self):
        evidence = fixture(replicas=2, minimum=1, capacity="2")
        other = deepcopy(evidence["job"]["spec"]["tasks"][0])
        other["name"] = "required"
        other["replicas"] = 1
        other["template"]["spec"]["nodeSelector"] = {"missing": "label"}
        evidence["job"]["spec"]["tasks"][0]["minAvailable"] = 0
        evidence["job"]["spec"]["tasks"].append(other)
        result = analyze_job(evidence)
        self.assertEqual(result["minimum_group"]["status"], "infeasible")

    def test_search_uncertainty_is_preserved(self):
        evidence = fixture(replicas=3, minimum=2)
        with patch("analyze_recovery_job.find_placement", return_value={
            "status": "unknown", "placements": [],
            "reason": "Test search limit", "states": 1,
        }):
            result = analyze_job(evidence)
        self.assertEqual(result["all_remaining"]["status"], "unknown")
        self.assertEqual(result["minimum_group"]["status"], "unknown")

    def test_input_evidence_is_not_modified(self):
        evidence = fixture()
        before = deepcopy(evidence)
        analyze_job(evidence)
        self.assertEqual(evidence, before)


if __name__ == "__main__":
    unittest.main()
