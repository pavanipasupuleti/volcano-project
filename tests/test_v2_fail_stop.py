import csv
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import run_v2


class V2FailStopTests(unittest.TestCase):
    def exercise(self, field=None, teardown_failure=False):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan = root / "plan.csv"
            with plan.open("w", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["run_id", "scenario"])
                writer.writerows([["r1", "sample"], ["r2", "sample"]])

            scenario = SimpleNamespace(
                name="sample",
                setup_script="setup.sh",
                teardown_script="teardown.sh",
            )
            row = {"run_error": "", "cleanup_error": ""}
            if field:
                row[field] = "simulated failure"

            def script_effect(path):
                if teardown_failure and Path(path).name == "teardown.sh":
                    raise subprocess.CalledProcessError(1, ["bash", str(path)])

            argv = [
                "run_v2.py",
                "--plan", str(plan),
                "--output-csv", str(root / "results.csv"),
                "--raw-dir", str(root / "raw"),
            ]
            with ExitStack() as stack:
                stack.enter_context(patch.object(sys, "argv", argv))
                stack.enter_context(patch.object(
                    run_v2, "point_runner_at_v2", return_value=root))
                stack.enter_context(patch.object(
                    run_v2.config, "catalog_by_name",
                    return_value={"sample": scenario}))
                execute = stack.enter_context(patch.object(
                    run_v2.rs, "run_scenario", return_value=row))
                scripts = stack.enter_context(patch.object(
                    run_v2, "script", side_effect=script_effect))

                if field or teardown_failure:
                    with self.assertRaises(
                        (SystemExit, RuntimeError, subprocess.CalledProcessError)
                    ) as caught:
                        run_v2.main()
                    if isinstance(caught.exception, SystemExit):
                        self.assertNotIn(caught.exception.code, (None, 0))
                    self.assertEqual(execute.call_count, 1)
                    self.assertEqual(
                        [Path(call.args[0]).name for call in scripts.call_args_list],
                        ["setup.sh", "teardown.sh"],
                    )
                else:
                    run_v2.main()
                    self.assertEqual(execute.call_count, 2)
                    self.assertEqual(scripts.call_count, 4)

    def test_success_continues_to_next_run(self):
        self.exercise()

    def test_run_error_stops_after_teardown(self):
        self.exercise(field="run_error")

    def test_cleanup_error_stops_after_teardown(self):
        self.exercise(field="cleanup_error")

    def test_teardown_failure_stops_next_run(self):
        self.exercise(teardown_failure=True)


if __name__ == "__main__":
    unittest.main()
