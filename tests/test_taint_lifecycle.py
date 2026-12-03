import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from execution_scope import ExecutionScope
from experiment_session import ExperimentSession

FAULT = {'key': 'injected/fault', 'value': 'true', 'effect': 'NoSchedule'}
POOL = 'experiments.volcano-project/pool'


def node(name='n', taints=None):
    return {'metadata': {'name': name, 'uid': name, 'resourceVersion': '1',
                         'labels': {POOL: 'test-pool'},
                         'annotations': {'kwok.x-k8s.io/node': 'fake'}},
            'spec': {'taints': taints or []}}


class TaintLifecycleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.session = ExperimentSession(
            ExecutionScope('kind-volcano-project', 'test-pool'), self.root / 'state')

    def record(self, session):
        session.taints.append({'name': 'n', 'uid': 'n', 'before': [], 'after': [FAULT]})
        session.save()

    def test_preexisting_fault_on_later_node_prevents_all_patches(self):
        script = self.root / 'fault.setup.sh'
        script.write_text('#!/usr/bin/env bash\nset -euo pipefail\n'
                          'kubectl taint nodes --all injected/fault=true:NoSchedule --overwrite\n')
        with self.session as session:
            with patch.object(session, 'command', return_value=json.dumps(
                    {'items': [node('first'), node('second', [FAULT])]})) as api, patch.object(
                        session, 'get', return_value=node('first', [FAULT])):
                with self.assertRaisesRegex(RuntimeError, 'already exists'):
                    session.fault_script(script)
                self.assertEqual(api.call_count, 1)
                self.assertEqual(api.call_args.args[0], 'get')
                self.assertFalse(session.taints)

    def test_ownership_change_during_cleanup_keeps_evidence(self):
        with self.session as session:
            self.record(session)
            changed = node()
            changed['metadata']['labels'][POOL] = 'other-pool'
            with patch.object(session, 'get', side_effect=[node(taints=[FAULT]), changed]), patch.object(session, 'command'):
                with self.assertRaisesRegex(RuntimeError, 'verification failed'):
                    session.restore_taints()
            self.assertEqual(len(session.taints), 1)

    def test_concurrent_taint_change_is_not_overwritten(self):
        with self.session as session:
            self.record(session)
            other = {'key': 'other', 'value': 'true', 'effect': 'NoSchedule'}
            with patch.object(session, 'get', side_effect=[node(taints=[other, FAULT]), node(taints=[other])]), patch.object(session, 'command') as api:
                session.restore_taints()
                operations = json.loads(api.call_args.args[-1])
                self.assertEqual(operations[-1], {'op': 'remove', 'path': '/spec/taints/1'})
                self.assertFalse(any(op['op'] == 'replace' for op in operations))
            self.assertFalse(session.taints)

    def test_changed_injected_value_is_refused(self):
        with self.session as session:
            self.record(session)
            changed = dict(FAULT, value='someone-else')
            with patch.object(session, 'get', return_value=node(taints=[changed])), patch.object(session, 'command') as api:
                with self.assertRaisesRegex(RuntimeError, 'changed or duplicated'):
                    session.restore_taints()
                api.assert_not_called()
            self.assertTrue(session.taints)

    def test_already_absent_fault_needs_no_patch(self):
        with self.session as session:
            self.record(session)
            with patch.object(session, 'get', return_value=node()), patch.object(session, 'command') as api:
                session.restore_taints()
                api.assert_not_called()
            self.assertFalse(session.taints)

    def test_controller_taint_transition_preserved(self):
        with self.session as session:
            before = [{'key': 'node.kubernetes.io/not-ready', 'effect': 'NoSchedule'}]
            session.taints.append({'name': 'n', 'uid': 'n', 'before': before, 'after': before + [FAULT]})
            other = {'key': 'node.kubernetes.io/unschedulable', 'effect': 'NoSchedule'}
            with patch.object(session, 'get', side_effect=[node(taints=[FAULT, other]), node(taints=[other])]), patch.object(session, 'command') as api:
                session.restore_taints()
                operations = json.loads(api.call_args.args[-1])
                self.assertEqual(operations[-1], {'op': 'remove', 'path': '/spec/taints/0'})
                self.assertIn({'op': 'test', 'path': '/spec/taints', 'value': [FAULT, other]}, operations)
            self.assertFalse(session.taints)

    def test_successful_cleanup_verifies_and_clears_record(self):
        with self.session as session:
            self.record(session)
            with patch.object(session, 'get', side_effect=[node(taints=[FAULT]), node()]), patch.object(session, 'command') as api:
                session.restore_taints()
                operations = json.loads(api.call_args.args[-1])
                self.assertIn({'op': 'test', 'path': '/metadata/uid', 'value': 'n'}, operations)
                self.assertIn({'op': 'test', 'path': '/spec/taints', 'value': [FAULT]}, operations)
            self.assertFalse(session.taints)
