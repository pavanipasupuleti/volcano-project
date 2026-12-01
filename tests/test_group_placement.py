"""Regression tests for group placement."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from group_placement import find_placement


def make_node(name, labels=None):
    return {
        "metadata": {"name": name, "labels": labels or {}},
        "spec": {},
        "status": {"conditions": [{"type": "Ready", "status": "True"}]},
    }


def make_pod(cpu, selector=None):
    spec = {"containers": [{
        "name": "worker",
        "resources": {"requests": {"cpu": cpu}},
    }]}
    if selector:
        spec["nodeSelector"] = selector
    return {"spec": spec}


def capacity(cpu_m):
    return {"cpu_m": cpu_m, "memory_bytes": 8 * 1024**3, "pods": 108}


class GroupPlacementTests(unittest.TestCase):
    def setUp(self):
        self.nodes = [make_node(f"node-{i}") for i in range(3)]
        self.available = {n["metadata"]["name"]: capacity(3900)
                          for n in self.nodes}

    def test_four_2cpu_pods_are_infeasible(self):
        pods = [make_pod("2") for _ in range(4)]
        result = find_placement(pods, self.nodes, self.available)
        self.assertEqual(result["status"], "infeasible")
        self.assertEqual(result["placements"], [])

    def test_four_1cpu_pods_are_feasible(self):
        pods = [make_pod("1") for _ in range(4)]
        result = find_placement(pods, self.nodes, self.available)
        self.assertEqual(result["status"], "feasible")
        self.assertEqual(len(result["placements"]), 4)

    def test_search_backtracks_to_find_placement(self):
        nodes = [
            make_node("X", {"a": "1", "b": "1"}),
            make_node("Y", {"a": "1"}),
            make_node("Z", {"b": "1", "z": "1"}),
        ]
        available = {n["metadata"]["name"]: capacity(2000) for n in nodes}
        pods = [
            make_pod("2", {"a": "1"}),   # P: X or Y
            make_pod("2", {"b": "1"}),   # Q: X or Z
            make_pod("2", {"z": "1"}),   # R: Z only
        ]
        result = find_placement(pods, nodes, available)
        self.assertEqual(result["status"], "feasible")
        placed = {p["pod_index"]: p["node"] for p in result["placements"]}
        self.assertEqual(placed, {0: "Y", 1: "X", 2: "Z"})
        self.assertGreater(result["states"], 3)

    def test_small_budget_gives_unknown(self):
        pods = [make_pod("1") for _ in range(4)]
        result = find_placement(pods, self.nodes, self.available,
                                max_states=1)
        self.assertEqual(result["status"], "unknown")

    def test_no_eligible_node_is_infeasible(self):
        pods = [make_pod("1", {"type": "gpu"})]
        result = find_placement(pods, self.nodes, self.available)
        self.assertEqual(result["status"], "infeasible")
        self.assertEqual(result["unplaceable_pod_indices"], [0])

    def test_input_capacity_is_not_modified(self):
        before = deepcopy(self.available)
        find_placement([make_pod("1") for _ in range(4)],
                       self.nodes, self.available)
        self.assertEqual(self.available, before)

    def test_too_many_pods_gives_unknown(self):
        result = find_placement([{"spec": {}}] * 65, [], {})
        self.assertEqual(result["status"], "unknown")

    def test_bad_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            find_placement([], self.nodes + [self.nodes[0]], self.available)
        with self.assertRaises(ValueError):
            find_placement([], self.nodes, {})
        with self.assertRaises(ValueError):
            find_placement([], self.nodes, self.available, max_states=0)


if __name__ == "__main__":
    unittest.main()
