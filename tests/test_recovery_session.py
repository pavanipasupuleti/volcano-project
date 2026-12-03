import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import recovery_session as recovery
from experiment_session import ExperimentSession, current


class RecoverySessionTests(unittest.TestCase):
    def test_nested_launch_reuses_parent_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with ExperimentSession(recovery.RECOVERY_SCOPE, root) as session:
                with patch.object(recovery, 'ROOT', root), patch.object(
                        sys, 'argv', ['demo', '--execute']), patch.object(
                        recovery, 'ExperimentSession') as constructor:
                    def trial():
                        self.assertIs(current(), session)
                        return 0
                    self.assertEqual(recovery.recovery_launch(trial), 0)
                    constructor.assert_not_called()

    def test_failed_workflow_preserves_blocking_journal(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            session = ExperimentSession(recovery.RECOVERY_SCOPE, root / 'state')
            with patch.object(recovery, 'ROOT', root), patch.object(
                    sys, 'argv', ['demo', '--execute']), patch.object(
                    recovery, 'ExperimentSession', return_value=session):
                with self.assertRaisesRegex(RuntimeError, 'failed'):
                    recovery.recovery_launch(lambda: 1)
            evidence = json.loads(session.journal.read_text())
            self.assertIn('failed', evidence['error'])
            with self.assertRaisesRegex(RuntimeError, 'Unresolved'):
                with ExperimentSession(recovery.RECOVERY_SCOPE, root / 'state'):
                    self.fail('Failure must block subsequent experiments')

    def test_nested_execution_captures_logs_and_restores_argv(self):
        with tempfile.TemporaryDirectory() as folder:
            with ExperimentSession(recovery.RECOVERY_SCOPE, folder) as session:
                previous = sys.argv
                def fake_run(*args, **kwargs):
                    self.assertIs(current(), session)
                    print('Evidence: simulated')
                    raise SystemExit(0)
                with patch.object(recovery.runpy, 'run_path', side_effect=fake_run):
                    result = recovery.run_nested_demo(
                        recovery.ROOT / 'scripts/live_cpu_recovery.py', ['--execute'])
                self.assertEqual(result.returncode, 0)
                self.assertIn('Evidence: simulated', result.stdout)
                self.assertIs(sys.argv, previous)

    def test_pause_precedes_lock_and_callback(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'LIVE_EXPERIMENTS_PAUSED').touch()
            with patch.object(recovery, 'ROOT', root), patch.object(
                    sys, 'argv', ['demo', '--execute']), patch.object(
                    recovery, 'ExperimentSession') as constructor:
                with self.assertRaisesRegex(RuntimeError, 'paused'):
                    recovery.recovery_launch(lambda: self.fail('Must not run'))
                constructor.assert_not_called()
