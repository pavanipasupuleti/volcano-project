import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
from experiment_lock import experiment_lock


class ProcessLockTests(unittest.TestCase):
    def child(self, path):
        code = """
import sys
from experiment_lock import experiment_lock
try:
    with experiment_lock(sys.argv[1]):
        pass
except RuntimeError:
    sys.exit(23)
"""
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, "-c", code, str(path)],
            env=env, capture_output=True, text=True, timeout=10,
        )

    def test_second_process_cannot_enter(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "live.lock"
            with experiment_lock(path):
                result = self.child(path)
                self.assertEqual(result.returncode, 23, result.stderr)

    def test_lock_available_after_normal_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "live.lock"
            with experiment_lock(path):
                pass
            result = self.child(path)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_lock_released_after_exception(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "live.lock"
            with self.assertRaisesRegex(ValueError, "simulated"):
                with experiment_lock(path):
                    raise ValueError("simulated")
            result = self.child(path)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_lock_file_is_retained(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "live.lock"
            with experiment_lock(path):
                inode = path.stat().st_ino
            self.assertTrue(path.is_file())
            with experiment_lock(path):
                self.assertEqual(path.stat().st_ino, inode)


if __name__ == "__main__":
    unittest.main()
