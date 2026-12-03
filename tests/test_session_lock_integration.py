import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from execution_scope import ExecutionScope
from experiment_lock import experiment_lock
from experiment_session import ExperimentSession, current


class SessionLockIntegrationTests(unittest.TestCase):
    def test_second_process_cannot_start_session(self):
        code = """
import sys
from execution_scope import ExecutionScope
from experiment_session import ExperimentSession
try:
    with ExperimentSession(
        ExecutionScope("kind-volcano-project", "test-pool"),
        sys.argv[1],
    ):
        pass
except RuntimeError as error:
    print(error)
    sys.exit(23)
"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scope = ExecutionScope("kind-volcano-project", "test-pool")
            env = dict(os.environ)
            env["PYTHONPATH"] = str(SRC)
            env["PYTHONDONTWRITEBYTECODE"] = "1"

            with ExperimentSession(scope, root) as session:
                before = session.journal.read_bytes()
                result = subprocess.run(
                    [sys.executable, "-c", code, str(root)],
                    env=env, capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(result.returncode, 23, result.stderr)
                self.assertIn("lock", result.stdout.lower())
                self.assertEqual(session.journal.read_bytes(), before)
                self.assertIs(current(), session)

    def test_failed_journal_save_releases_lock_but_blocks_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scope = ExecutionScope("kind-volcano-project", "test-pool")
            session = ExperimentSession(scope, root)

            with self.assertRaisesRegex(OSError, "disk failure"):
                with session:
                    session.save = unittest.mock.Mock(
                        side_effect=OSError("disk failure")
                    )
                    raise RuntimeError("experiment failed")

            self.assertTrue(session.journal.exists())
            with self.assertRaises(RuntimeError):
                current()

            # The OS lock is released despite the failed journal update.
            with experiment_lock(root / "live.lock"):
                pass

            # Existing evidence still prevents another experiment.
            with self.assertRaisesRegex(RuntimeError, "Unresolved"):
                with ExperimentSession(scope, root):
                    self.fail("Restart must be blocked")


if __name__ == "__main__":
    unittest.main()
