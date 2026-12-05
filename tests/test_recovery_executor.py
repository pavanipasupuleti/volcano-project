"""Shared executor ownership, ambiguous creation, and cleanup barriers."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from execution_scope import ExecutionScope
from recovery_executor import RecoveryExecutor, finalize
from recovery_policy import load_policy


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.session = Mock(owner='owner', records=[], scope=ExecutionScope('kind-volcano-project','test'))
        with patch('recovery_executor.current', return_value=self.session):
            self.executor = RecoveryExecutor(self.session, load_policy(), 'experiment', Path(self.temp.name))

    def test_ambiguous_create_keeps_durable_intent(self):
        self.executor.get = Mock(return_value=None)
        self.executor.command = Mock(side_effect=TimeoutError('API timeout'))
        with self.assertRaises(TimeoutError):
            self.executor.create('namespaces', {'apiVersion':'v1','kind':'Namespace','metadata':{'name':'test'}}, monotonic()+10)
        self.assertEqual(self.session.records[0]['name'], 'test')
        self.assertIsNone(self.session.records[0]['uid'])
        self.session.save.assert_called()

    def test_foreign_uid_refuses_cleanup_and_keeps_journal(self):
        record = dict(resource='nodes',name='node',uid='expected')
        self.session.records.append(record)
        self.executor.get = Mock(return_value={'metadata':{'name':'node','uid':'replacement','labels':self.executor.labels}})
        self.executor.command = Mock()
        with self.assertRaisesRegex(RuntimeError, 'ownership'):
            self.executor.cleanup()
        self.executor.command.assert_not_called()
        self.assertEqual(self.session.records, [record])

    def test_node_absence_does_not_skip_pod_gc_barrier(self):
        self.session.records.append(dict(resource='nodes',name='node',uid='uid'))
        self.executor.get = Mock(return_value=None)
        self.session.command.side_effect = ['{"items":[{"metadata":{"name":"daemon"}}]}','{"items":[]}']
        with patch('recovery_executor.sleep') as wait:
            self.executor.cleanup()
        self.assertEqual(self.session.command.call_count, 2)
        wait.assert_called_once()
        self.assertEqual(self.session.records, [])

    def test_gc_api_failure_keeps_resource_record(self):
        self.session.records.append(dict(resource='nodes',name='node',uid='uid'))
        self.executor.get = Mock(return_value=None)
        self.session.command.side_effect = RuntimeError('API failure')
        with self.assertRaisesRegex(RuntimeError, 'API failure'):
            self.executor.cleanup()
        self.assertEqual(len(self.session.records), 1)

    def test_create_cannot_escape_namespace(self):
        with self.assertRaises(ValueError):
            self.executor.create('namespaces', {'metadata':{'name':'foreign'}}, monotonic()+10)
        self.session.command.assert_not_called()

    def test_cleanup_failure_preserves_recovery_outcome(self):
        self.executor.cleanup = Mock(side_effect=RuntimeError('API failure'))
        result = finalize(self.executor, {'status':'successful_repair'})
        self.assertEqual(result['status'], 'cleanup_failure')
        self.assertEqual(result['recovery_status'], 'successful_repair')
        self.assertIn('API failure', result['cleanup'])

    def test_uncordon_allows_controller_labels_and_guards_owned_fields(self):
        labels={**self.executor.labels,'beta.kubernetes.io/os':'linux'}
        node = {'metadata':{'name':'node','uid':'uid','resourceVersion':'old', 'labels':labels},
                'status':{'allocatable':{'cpu':'4'}},'spec':{'unschedulable':True}}
        self.executor.command = Mock()
        self.executor.get = Mock(return_value={**node, 'spec':{'unschedulable':False}})
        self.executor.uncordon(node, monotonic()+10)
        import json
        args = self.executor.command.call_args.args
        operations = json.loads(args[args.index('-p')+1])
        tests = {op['path']:op['value'] for op in operations if op['op']=='test'}
        self.assertEqual(tests['/metadata/uid'], 'uid')
        for key,value in self.executor.labels.items():
            escaped=key.replace('~','~0').replace('/','~1')
            self.assertEqual(tests[f'/metadata/labels/{escaped}'],value)
        self.assertNotIn('/metadata/labels',tests)
        self.assertNotIn('/status/allocatable', tests)
        self.assertIs(tests['/spec/unschedulable'], True)
        self.assertNotIn('/metadata/resourceVersion', tests)
