import csv
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import run_default


class DefaultFailStopTests(unittest.TestCase):
    def exercise(self, failure=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = root / "catalog.csv"
            output = root / "results.csv"
            with catalog.open("w", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow([
                    "scenario", "injected_cause",
                    "setup_script", "teardown_script",
                ])
                writer.writerow([
                    "sample", "healthy", "setup.sh", "teardown.sh",
                ])

            def kubectl_effect(*args, **kwargs):
                if failure == "execution" and args[0] == "create":
                    raise RuntimeError("simulated execution failure")
                if failure == "cleanup" and args[0] == "delete":
                    raise RuntimeError("simulated cleanup failure")
                return ""

            def script_effect(name):
                if failure == "teardown" and name == "teardown.sh":
                    raise RuntimeError("simulated teardown failure")

            argv = [
                "run_default.py",
                "--catalog", str(catalog),
                "--per-scenario", "2",
                "--output-csv", str(output),
                "--raw-dir", str(root / "raw"),
            ]
            with ExitStack() as stack:
                stack.enter_context(patch.object(sys, "argv", argv))
                kube = stack.enter_context(patch.object(
                    run_default, "kubectl", side_effect=kubectl_effect))
                scripts = stack.enter_context(patch.object(
                    run_default, "run_script", side_effect=script_effect))
                stack.enter_context(patch.object(
                    run_default, "pods_for", return_value=[]))
                stack.enter_context(patch.object(
                    run_default, "observe",
                    return_value=[{
                        "spec": {"nodeName": "fake-node"},
                        "status": {"phase": "Running"},
                    }]))

                if failure:
                    with self.assertRaises((SystemExit, RuntimeError)) as caught:
                        run_default.main()
                    if isinstance(caught.exception, SystemExit):
                        self.assertNotIn(caught.exception.code, (None, 0))
                else:
                    run_default.main()

                expected = 1 if failure else 2
                creates = [
                    call for call in kube.call_args_list
                    if call.args[0] == "create"
                ]
                deletes = [
                    call for call in kube.call_args_list
                    if call.args[0] == "delete"
                ]
                self.assertEqual(len(creates), expected)
                self.assertEqual(len(deletes), expected)
                self.assertEqual(
                    [call.args[0] for call in scripts.call_args_list],
                    ["setup.sh", "teardown.sh"] * expected,
                )

            with output.open(newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), expected)
            if failure:
                field = (
                    "run_error" if failure == "execution"
                    else "cleanup_error"
                )
                self.assertIn("simulated", rows[0][field])
            else:
                for row in rows:
                    self.assertEqual(row["run_error"], "")
                    self.assertEqual(row["cleanup_error"], "")

    def test_success_continues(self):
        self.exercise()

    def test_execution_failure_stops_and_records_error(self):
        self.exercise("execution")

    def test_cleanup_failure_stops_and_records_error(self):
        self.exercise("cleanup")

    def test_teardown_failure_stops_and_records_error(self):
        self.exercise("teardown")


if __name__ == "__main__":
    unittest.main()
