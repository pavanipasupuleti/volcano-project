"""Tests for pod requests and node capacity accounting."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from resource_accounting import node_capacity, pod_requests


def container(cpu="100m", memory="50Mi"):
    return {
        "name": "app",
        "resources": {"requests": {"cpu": cpu, "memory": memory}},
    }


def pod(name="sample", phase="Running", assigned=True):
    spec = {"containers": [container()]}
    if assigned:
        spec["nodeName"] = "node-a"
    return {
        "metadata": {"name": name, "namespace": "test"},
        "spec": spec,
        "status": {"phase": phase},
    }


def evidence(pods):
    return {
        "nodes": {"items": [{
            "metadata": {"name": "node-a"},
            "status": {"allocatable": {
                "cpu": "4", "memory": "8Gi", "pods": "110",
            }},
        }]},
        "pods": {"items": pods},
    }


class ResourceAccountingTests(unittest.TestCase):
    def test_subtracts_assigned_requests_and_pod_slots(self):
        result = node_capacity(evidence([pod()]))["node-a"]["available"]
        self.assertEqual(result, {
            "cpu_m": 3900,
            "memory_bytes": 8 * 1024**3 - 50 * 1024**2,
            "pods": 109,
        })

    def test_completed_and_unassigned_pods_do_not_reserve_capacity(self):
        rows = [
            pod("success", "Succeeded"),
            pod("failed", "Failed"),
            pod("waiting", "Pending", assigned=False),
        ]
        result = node_capacity(evidence(rows))["node-a"]
        self.assertEqual(result["requested"],
                         {"cpu_m": 0, "memory_bytes": 0, "pods": 0})

    def test_assigned_pending_and_terminating_pods_still_count(self):
        pending = pod("pending", "Pending")
        terminating = pod("terminating")
        terminating["metadata"]["deletionTimestamp"] = "2026-11-30T00:00:00Z"
        result = node_capacity(evidence([pending, terminating]))["node-a"]
        self.assertEqual(result["requested"]["cpu_m"], 200)
        self.assertEqual(result["requested"]["pods"], 2)

    def test_init_maximum_and_overhead(self):
        value = pod()
        value["spec"]["containers"] = [
            container("500m", "100Mi"), container("500m", "100Mi"),
        ]
        value["spec"]["initContainers"] = [
            container("2", "50Mi"), container("100m", "300Mi"),
        ]
        value["spec"]["overhead"] = {"cpu": "100m", "memory": "10Mi"}
        self.assertEqual(pod_requests(value), {
            "cpu_m": 2100, "memory_bytes": 310 * 1024**2, "pods": 1,
        })

    def test_limit_fallback_and_explicit_zero(self):
        value = pod()
        value["spec"]["containers"] = [{
            "name": "app",
            "resources": {
                "requests": {"cpu": "0"},
                "limits": {"cpu": "2", "memory": "64Mi"},
            },
        }]
        result = pod_requests(value)
        self.assertEqual(result["cpu_m"], 0)
        self.assertEqual(result["memory_bytes"], 64 * 1024**2)

    def test_negative_remaining_capacity_is_visible(self):
        value = pod()
        value["spec"]["containers"] = [container("5")]
        result = node_capacity(evidence([value]))["node-a"]
        self.assertEqual(result["available"]["cpu_m"], -1000)

    def test_missing_assigned_node_is_rejected(self):
        value = pod()
        value["spec"]["nodeName"] = "missing"
        with self.assertRaisesRegex(ValueError, "missing"):
            node_capacity(evidence([value]))

    def test_duplicate_pods_are_rejected(self):
        value = pod()
        with self.assertRaisesRegex(ValueError, "Duplicate pod"):
            node_capacity(evidence([value, copy.deepcopy(value)]))

    def test_unsupported_features_are_rejected(self):
        examples = []

        value = pod()
        value["spec"]["resources"] = {"requests": {"cpu": "1"}}
        examples.append(value)

        value = pod()
        sidecar = container()
        sidecar["restartPolicy"] = "Always"
        value["spec"]["initContainers"] = [sidecar]
        examples.append(value)

        value = pod()
        value["spec"]["containers"][0]["resources"]["requests"]["example.com/gpu"] = "1"
        examples.append(value)

        for index, value in enumerate(examples):
            with self.subTest(case=index):
                with self.assertRaises(ValueError):
                    pod_requests(value)


if __name__ == "__main__":
    unittest.main()
