import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import collect_recovery_evidence as collector
import kube


def response(value):
    return SimpleNamespace(
        returncode=0, stdout=json.dumps(value), stderr="")


class CollectorScopeIntegrationTests(unittest.TestCase):
    def test_cluster_reads_use_context_and_all_namespaces(self):
        with patch.object(
            kube.subprocess, "run",
            side_effect=[
                response({"items": []}),
                response({"items": []}),
            ],
        ) as process:
            evidence = collector.collect("recovery-test")

        self.assertEqual(evidence["namespace"], "recovery-test")
        self.assertEqual(process.call_count, 2)
        commands = [call.args[0] for call in process.call_args_list]
        for command in commands:
            self.assertEqual(command[:3], [
                "kubectl", "--context", "kind-volcano-project",
            ])
            self.assertIn("get", command)
        self.assertIn("nodes", commands[0])
        self.assertNotIn("--namespace", commands[0])
        self.assertIn("pods", commands[1])
        self.assertIn("--all-namespaces", commands[1])
        self.assertNotIn("--namespace", commands[1])

    def test_job_reads_use_requested_namespace(self):
        job = {
            "metadata": {"uid": "job-uid", "generation": 1},
            "spec": {"minAvailable": 1},
        }
        with patch.object(
            kube.subprocess, "run",
            side_effect=[
                response(job),
                response({"items": []}),
                response({"items": []}),
                response(job),
            ],
        ) as process:
            evidence = collector.collect("recovery-test", "sample-job")

        self.assertEqual(evidence["job"], job)
        self.assertEqual(process.call_count, 4)
        for index in (0, 3):
            command = process.call_args_list[index].args[0]
            self.assertEqual(command[:5], [
                "kubectl", "--context", "kind-volcano-project",
                "--namespace", "recovery-test",
            ])
            self.assertIn("jobs.batch.volcano.sh", command)
            self.assertIn("sample-job", command)
            self.assertNotIn("--all-namespaces", command)


if __name__ == "__main__":
    unittest.main()
