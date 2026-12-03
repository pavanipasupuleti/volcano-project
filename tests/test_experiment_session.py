import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from execution_scope import ExecutionScope
from experiment_session import ExperimentSession, current, OWNER, launch

class SessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.scope = ExecutionScope('kind-volcano-project', 'test-pool')

    def session(self):
        return ExperimentSession(self.scope, self.root)

    def test_missing_session_refused(self):
        with self.assertRaises(RuntimeError):
            current()

    def test_contention_blocks_second_session(self):
        with self.session() as first:
            with self.assertRaisesRegex(RuntimeError, 'lock'):
                with self.session():
                    pass
            self.assertIs(current(), first)

    def test_clean_session_releases_lock(self):
        with self.session():
            pass
        with self.session():
            pass
        self.assertEqual(len(list(self.root.glob('*.complete.json'))), 2)

    def test_exception_blocks_restart_and_keeps_journal(self):
        with self.assertRaises(ValueError):
            with self.session():
                raise ValueError('failed')
        self.assertEqual(len(list(self.root.glob('*.active.json'))), 1)
        with self.assertRaisesRegex(RuntimeError, 'Unresolved'):
            with self.session():
                pass

    def test_unfinished_resources_block_restart(self):
        with self.session() as session:
            session.records.append({'resource': 'pods', 'name': 'p', 'uid': None})
            session.save()
        with self.assertRaisesRegex(RuntimeError, 'Unresolved'):
            with self.session():
                pass

    def test_existing_resource_is_never_replaced(self):
        with self.session() as session:
            with patch.object(session, 'get', return_value={'metadata': {'uid': 'foreign'}}), patch.object(session, 'command') as api:
                with self.assertRaisesRegex(RuntimeError, 'pre-existing'):
                    session.create({'kind': 'Pod', 'metadata': {'name': 'p'}, 'spec': {}})
                api.assert_not_called()

    def test_foreign_namespace_rejected_before_api(self):
        with self.session() as session:
            with patch.object(session, 'command') as api:
                with self.assertRaises(ValueError):
                    session.create({'kind': 'Pod', 'metadata': {'name': 'p', 'namespace': 'other'}})
                api.assert_not_called()

    def test_create_records_intent_before_api(self):
        with self.session() as session:
            def create(*args, **kwargs):
                journal = json.loads(session.journal.read_text())
                self.assertEqual(journal['resources'][0]['name'], 'p')
                self.assertEqual(json.loads(kwargs['stdin'])['metadata']['labels'][OWNER], session.owner)
                return json.dumps({'metadata': {'uid': 'new'}})
            with patch.object(session, 'get', return_value=None), patch.object(session, 'command', side_effect=create):
                session.create({'kind': 'Pod', 'metadata': {'name': 'p'}, 'spec': {}})
            self.assertEqual(session.records[0]['uid'], 'new')

    def test_unrecorded_delete_refused(self):
        with self.session() as session:
            with patch.object(session, 'command') as api:
                with self.assertRaises(RuntimeError):
                    session.delete('pods', 'foreign')
                api.assert_not_called()

    def test_replaced_uid_is_not_deleted(self):
        with self.session() as session:
            session.records.append({'resource': 'pods', 'name': 'p', 'uid': 'old'})
            with patch.object(session, 'get', return_value={'metadata': {'uid': 'new', 'labels': {OWNER: session.owner}}}), patch.object(session, 'command') as api:
                with self.assertRaisesRegex(RuntimeError, 'UID'):
                    session.delete('pods', 'p')
                api.assert_not_called()

    def test_delete_uses_uid_precondition(self):
        with self.session() as session:
            session.records.append({'resource': 'pods', 'name': 'p', 'uid': 'owned'})
            obj = {'metadata': {'uid': 'owned', 'labels': {OWNER: session.owner}}}
            with patch.object(session, 'get', side_effect=[obj, None]), patch.object(session, 'command') as api:
                session.delete('pods', 'p')
                self.assertEqual(json.loads(api.call_args.kwargs['stdin'])['preconditions'], {'uid': 'owned'})
            self.assertFalse(session.records)

    def test_unknown_fault_script_refused(self):
        script = self.root / 'evil.setup.sh'
        script.write_text('kubectl delete nodes --all')
        with self.session() as session:
            with patch.object(session, 'command') as api:
                with self.assertRaises(ValueError):
                    session.fault_script(script)
                api.assert_not_called()

    def test_live_pause_blocks_before_callback(self):
        with patch.object(sys, 'argv', ['runner', '--context', 'kind-volcano-project', '--namespace', 'test-pool']), patch('experiment_session.ROOT', self.root):
            (self.root / 'LIVE_EXPERIMENTS_PAUSED').touch()
            with patch('experiment_session.ExperimentSession') as session:
                with self.assertRaisesRegex(RuntimeError, 'paused'):
                    launch(lambda: self.fail('callback must not execute'))
                session.assert_not_called()
