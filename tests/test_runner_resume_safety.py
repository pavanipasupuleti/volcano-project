import csv
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import run_default
import run_v2


class ResumeSafetyTests(unittest.TestCase):
    def exercise(self, runner, error_field=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            results = root / "results.csv"
            with results.open("w", newline="") as stream:
                writer = csv.DictWriter(
                    stream,
                    fieldnames=["run_id", "run_error", "cleanup_error"],
                )
                writer.writeheader()
                row = {
                    "run_id": "sample-d1",
                    "run_error": "",
                    "cleanup_error": "",
                }
                if error_field:
                    row[error_field] = "previous experiment failed"
                writer.writerow(row)

            if runner == "v2":
                if error_field:
                    with self.assertRaises((ValueError, RuntimeError, SystemExit)):
                        run_v2.done_ids(results)
                else:
                    self.assertEqual(
                        run_v2.done_ids(results), {"sample-d1"})
                return

            catalog = root / "catalog.csv"
            with catalog.open("w", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow([
                    "scenario", "injected_cause",
                    "setup_script", "teardown_script",
                ])
                writer.writerow(["sample", "healthy", "", ""])

            argv = [
                "run_default.py",
                "--catalog", str(catalog),
                "--output-csv", str(results),
                "--raw-dir", str(root / "raw"),
                "--per-scenario", "2",
                "--dry-run",
            ]
            before = results.read_bytes()
            with ExitStack() as stack:
                stack.enter_context(patch.object(sys, "argv", argv))
                pods = stack.enter_context(patch.object(
                    run_default, "pods_for", return_value=[]))
                kube = stack.enter_context(patch.object(
                    run_default, "kubectl"))
                scripts = stack.enter_context(patch.object(
                    run_default, "run_script"))

                if error_field:
                    with self.assertRaises(
                        (ValueError, RuntimeError, SystemExit)
                    ) as caught:
                        run_default.main()
                    if isinstance(caught.exception, SystemExit):
                        self.assertNotIn(caught.exception.code, (None, 0))
                    pods.assert_not_called()
                else:
                    run_default.main()
                    pods.assert_called_once_with("sample", "sample-d2")

                kube.assert_not_called()
                scripts.assert_not_called()
            self.assertEqual(results.read_bytes(), before)

    def test_v2_rejects_previous_run_error(self):
        self.exercise("v2", "run_error")

    def test_v2_rejects_previous_cleanup_error(self):
        self.exercise("v2", "cleanup_error")

    def test_v2_accepts_clean_history(self):
        self.exercise("v2")

    def test_default_rejects_previous_run_error(self):
        self.exercise("default", "run_error")

    def test_default_rejects_previous_cleanup_error(self):
        self.exercise("default", "cleanup_error")

    def test_default_skips_clean_completed_run(self):
        self.exercise("default")


if __name__ == "__main__":
    unittest.main()
