import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import experiment_session as sessions
from execution_scope import ExecutionScope


class FailureEvidenceTests(unittest.TestCase):
    def test_exception_reason_survives_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            scope = ExecutionScope('kind-volcano-project', 'test-pool')
            with self.assertRaisesRegex(RuntimeError, 'API unavailable'):
                with sessions.ExperimentSession(scope, root):
                    raise RuntimeError('API unavailable')
            evidence = json.loads(next(root.glob('*.active.json')).read_text())
            self.assertIn('API unavailable', evidence['error'])
            with self.assertRaisesRegex(RuntimeError, 'Unresolved'):
                with sessions.ExperimentSession(scope, root):
                    self.fail('unresolved experiment must block restart')

    def test_launcher_refuses_success_with_unresolved_resource(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            scope = ExecutionScope('kind-volcano-project', 'test-pool')
            session = sessions.ExperimentSession(scope, root / 'state')
            def incomplete():
                sessions.current().records.append({'name': 'unresolved'})
                sessions.current().save()
                return 0
            with patch.object(sessions, 'ROOT', root), patch.object(
                    sessions, 'ExperimentSession', return_value=session), patch.object(
                    sys, 'argv', ['runner', '--context', scope.context,
                                  '--namespace', scope.namespace]):
                with self.assertRaisesRegex(RuntimeError, 'unresolved resources'):
                    sessions.launch(incomplete)
            self.assertTrue(list((root / 'state').glob('*.active.json')))

    def test_unverified_taint_injection_retains_intent(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            script = root / 'fault.setup.sh'
            script.write_text('#!/usr/bin/env bash\nset -euo pipefail\n'
                              'kubectl taint nodes --all injected/fault=true:NoSchedule --overwrite\n')
            node = {'metadata': {'name': 'n', 'uid': 'uid', 'resourceVersion': '1',
                                 'labels': {'experiments.volcano-project/pool': 'test-pool'},
                                 'annotations': {'kwok.x-k8s.io/node': 'fake'}},
                    'spec': {'taints': []}}
            scope = ExecutionScope('kind-volcano-project', 'test-pool')
            with self.assertRaisesRegex(RuntimeError, 'verification failed'):
                with sessions.ExperimentSession(scope, root / 'state') as session:
                    with patch.object(session, 'command', side_effect=[
                            json.dumps({'items': [node]}), '']), patch.object(
                            session, 'get', return_value=node):
                        session.fault_script(script)
            evidence = json.loads(next((root / 'state').glob('*.active.json')).read_text())
            self.assertEqual(evidence['taints'][0]['uid'], 'uid')
            self.assertIn('verification failed', evidence['error'])
