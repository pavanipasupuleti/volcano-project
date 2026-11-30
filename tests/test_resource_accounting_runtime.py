"""Regression tests for runtime resource observations."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from resource_accounting import pod_requests


class RuntimeResourceTests(unittest.TestCase):
    def setUp(self):
        resources = {
            "requests": {"cpu": "100m", "memory": "70Mi"},
            "limits": {"memory": "170Mi"},
        }
        self.pod = {
            "spec": {"containers": [
                {"name": "app", "resources": resources}
            ]},
            "status": {"containerStatuses": [{
                "name": "app",
                "allocatedResources": copy.deepcopy(resources["requests"]),
                "resources": copy.deepcopy(resources),
            }]},
        }

    def test_matching_runtime_requests_are_accepted(self):
        self.assertEqual(pod_requests(self.pod), {
            "cpu_m": 100,
            "memory_bytes": 70 * 1024**2,
            "pods": 1,
        })

    def test_equivalent_units_are_accepted(self):
        item = self.pod["status"]["containerStatuses"][0]
        item["allocatedResources"]["cpu"] = "0.1"
        item["resources"]["requests"]["memory"] = str(70 * 1024**2)
        self.assertEqual(pod_requests(self.pod)["cpu_m"], 100)

    def test_differing_allocated_requests_are_rejected(self):
        item = self.pod["status"]["containerStatuses"][0]
        item["allocatedResources"]["cpu"] = "200m"
        with self.assertRaisesRegex(ValueError, "differ"):
            pod_requests(self.pod)

    def test_differing_runtime_requests_are_rejected(self):
        item = self.pod["status"]["containerStatuses"][0]
        item["resources"]["requests"]["memory"] = "100Mi"
        with self.assertRaisesRegex(ValueError, "differ"):
            pod_requests(self.pod)

    def test_active_resize_is_rejected(self):
        self.pod["status"]["conditions"] = [
            {"type": "PodResizeInProgress", "status": "True"}
        ]
        with self.assertRaisesRegex(ValueError, "resize"):
            pod_requests(self.pod)


if __name__ == "__main__":
    unittest.main()
