import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from execution_scope import ExecutionScope


class ExecutionScopeTests(unittest.TestCase):
    def test_namespaced_command_is_explicit(self):
        scope = ExecutionScope("kind-volcano-project", "experiment-one")
        self.assertEqual(
            scope.command("get", "pods"),
            [
                "kubectl",
                "--context", "kind-volcano-project",
                "--namespace", "experiment-one",
                "get", "pods",
            ],
        )

    def test_cluster_command_keeps_explicit_context(self):
        scope = ExecutionScope("kind-volcano-project", "experiment-one")
        self.assertEqual(
            scope.command("get", "nodes", cluster_scoped=True),
            ["kubectl", "--context", "kind-volcano-project", "get", "nodes"],
        )

    def test_context_must_be_explicit(self):
        for context in ("", " ", " kind-volcano-project", None):
            with self.subTest(context=context):
                with self.assertRaises(ValueError):
                    ExecutionScope(context, "experiment-one")

    def test_namespace_must_be_valid(self):
        for namespace in ("", " ", "Bad_Name", "-bad", "bad-", "a" * 64, None):
            with self.subTest(namespace=namespace):
                with self.assertRaises(ValueError):
                    ExecutionScope("kind-volcano-project", namespace)

    def test_command_cannot_override_target(self):
        scope = ExecutionScope("kind-volcano-project", "experiment-one")
        overrides = [
            ("--context", "other"),
            ("--context=other",),
            ("--namespace", "other"),
            ("--namespace=other",),
            ("-n", "other"),
            ("-nother",),
            ("--all-namespaces",),
            ("-A",),
            ("--kubeconfig", "/tmp/other"),
            ("--server=https://other",),
        ]
        for flags in overrides:
            with self.subTest(flags=flags):
                with self.assertRaises(ValueError):
                    scope.command("get", "pods", *flags)

    def test_scope_is_immutable(self):
        scope = ExecutionScope("kind-volcano-project", "experiment-one")
        with self.assertRaises(AttributeError):
            scope.context = "other"


if __name__ == "__main__":
    unittest.main()
