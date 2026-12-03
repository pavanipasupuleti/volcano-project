import csv
import json
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import run_v2


class FailureMarkerTests(unittest.TestCase):
    def exercise(self, setup_fails=False):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "results.csv"
            marker = Path(str(output) + ".blocked.json")
            plan = root / "plan.csv"
            plan.write_text("run_id,scenario\nr1,sample\nr2,sample\n")
            scenario = SimpleNamespace(
                name="sample",
                setup_script="setup.sh",
                teardown_script="teardown.sh",
            )

            def execute(*args):
                with output.open("w", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=[
                        "run_id", "run_error", "cleanup_error",
                    ])
                    writer.writeheader()
                    writer.writerow({
                        "run_id": "r1",
                        "run_error": "",
                        "cleanup_error": "",
                    })
                return {"run_error": "", "cleanup_error": ""}

            def script(path):
                name = Path(path).name
                if setup_fails and name == "setup.sh":
                    raise RuntimeError("simulated setup failure")
                if name == "teardown.sh":
                    raise RuntimeError("simulated teardown failure")

            argv = [
                "run_v2.py", "--plan", str(plan),
                "--output-csv", str(output),
                "--raw-dir", str(root / "raw"),
            ]
            with ExitStack() as stack:
                stack.enter_context(patch.object(sys, "argv", argv))
                stack.enter_context(patch.object(
                    run_v2, "point_runner_at_v2", return_value=root))
                stack.enter_context(patch.object(
                    run_v2.config, "catalog_by_name",
                    return_value={"sample": scenario}))
                scripts = stack.enter_context(patch.object(
                    run_v2, "script", side_effect=script))
                runner = stack.enter_context(patch.object(
                    run_v2.rs, "run_scenario", side_effect=execute))

                with self.assertRaises((RuntimeError, SystemExit)):
                    run_v2.main()

                self.assertEqual(runner.call_count, 0 if setup_fails else 1)
                self.assertEqual(
                    [Path(c.args[0]).name for c in scripts.call_args_list],
                    ["setup.sh", "teardown.sh"],
                )
                self.assertTrue(
                    marker.is_file(),
                    "Teardown failure must leave persistent restart evidence",
                )
                evidence = json.loads(marker.read_text())
                self.assertEqual(evidence["run_id"], "r1")
                self.assertIn(
                    "simulated teardown failure",
                    evidence["teardown_error"],
                )
                if setup_fails:
                    self.assertIn(
                        "simulated setup failure", evidence["run_error"])
                    self.assertFalse(output.exists())

                saved_marker = marker.read_bytes()
                saved_csv = output.read_bytes() if output.exists() else None
                scripts.reset_mock()
                runner.reset_mock()

                with self.assertRaises((RuntimeError, ValueError, SystemExit)):
                    run_v2.main()

                scripts.assert_not_called()
                runner.assert_not_called()
                self.assertEqual(marker.read_bytes(), saved_marker)
                self.assertEqual(
                    output.read_bytes() if output.exists() else None,
                    saved_csv,
                )

    def test_teardown_failure_persists_and_blocks_restart(self):
        self.exercise()

    def test_setup_and_teardown_failure_blocks_without_csv(self):
        self.exercise(setup_fails=True)


if __name__ == "__main__":
    unittest.main()
