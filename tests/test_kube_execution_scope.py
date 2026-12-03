import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import kube
from execution_scope import ExecutionScope


class KubeExecutionScopeTests(unittest.TestCase):
    def setUp(self):
        self.scope = ExecutionScope(
            "kind-volcano-project", "experiment-one")
        self.process_patch = patch.object(
            kube.subprocess, "run",
            return_value=SimpleNamespace(
                returncode=0, stdout='{"items": []}', stderr=""),
        )
        self.process = self.process_patch.start()
        self.addCleanup(self.process_patch.stop)

    def test_namespaced_call_uses_scope(self):
        result = kube.kubectl("get", "pods", scope=self.scope)
        self.assertEqual(result, '{"items": []}')
        command = self.process.call_args.args[0]
        self.assertEqual(command, [
            "kubectl", "--context", "kind-volcano-project",
            "--namespace", "experiment-one", "get", "pods",
        ])

    def test_unscoped_call_refused_before_subprocess(self):
        with self.assertRaises(ValueError):
            kube.kubectl("get", "pods")
        self.process.assert_not_called()

    def test_cluster_call_uses_explicit_context(self):
        kube.kubectl(
            "get", "nodes", scope=self.scope, cluster_scoped=True)
        self.assertEqual(self.process.call_args.args[0], [
            "kubectl", "--context", "kind-volcano-project",
            "get", "nodes",
        ])

    def test_all_namespace_read_preserved(self):
        result = kube.kubectl_json(
            "get", "pods", scope=self.scope, all_namespaces=True)
        self.assertEqual(result, {"items": []})
        command = self.process.call_args.args[0]
        self.assertEqual(
            command[:3],
            ["kubectl", "--context", "kind-volcano-project"],
        )
        self.assertIn("--all-namespaces", command)
        self.assertNotIn("--namespace", command)
        self.assertEqual(command[-2:], ["-o", "json"])
        self.assertEqual(command[3:6], ["get", "--all-namespaces", "pods"])

    def test_all_namespace_mutation_refused(self):
        with self.assertRaises(ValueError):
            kube.kubectl(
                "delete", "pods",
                scope=self.scope, all_namespaces=True,
            )
        self.process.assert_not_called()

    def test_scope_override_refused(self):
        with self.assertRaises(ValueError):
            kube.kubectl(
                "get", "pods", "--context", "another-cluster",
                scope=self.scope,
            )
        self.process.assert_not_called()


if __name__ == "__main__":
    unittest.main()
