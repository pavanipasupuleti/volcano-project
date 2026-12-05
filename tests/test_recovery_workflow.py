from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from test_analyze_recovery_job import fixture
from recover_owned_taint import workflow
from recovery_policy import load_policy


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name) / 'result'
        self.policy = load_policy()
        self.evidence = fixture(replicas=1, minimum=1)
        evidence = self.evidence
        evidence.update(context=self.policy['context'], namespace='test')
        pool = self.policy['experiment_label_key']
        node = evidence['nodes']['items'][0]
        node['metadata'].update(uid='node-uid', resourceVersion='1',
                                annotations={'kwok.x-k8s.io/node': 'fake'})
        node['metadata']['labels'].update({pool: 'experiment', 'recovery.volcano-project/demo-run': 'owner'})
        self.fault = deepcopy(self.policy['removable_taints'][0])
        node['spec']['taints'] = [self.fault]
        evidence['job']['spec']['tasks'][0]['template']['spec']['nodeSelector'] = {pool: 'experiment'}
        evidence['pods']['items'][0]['spec']['nodeSelector'] = {pool: 'experiment'}
        self.ownership = {'node': node['metadata']['name'], 'uid': 'node-uid',
                          'added_by': 'owner', 'taint': self.fault}

    def observation(self, completed=False):
        value = deepcopy(self.evidence)
        stamp = datetime.now(timezone.utc).isoformat()
        value.update(collection_started_at=stamp, collection_finished_at=stamp)
        if completed:
            value['nodes']['items'][0]['spec']['taints'] = []
            pod = value['pods']['items'][0]
            pod['spec']['nodeName'] = 'node-a'
            pod['status']['phase'] = 'Succeeded'
        return value

    def test_complete_loop_applies_once_then_verifies(self):
        observe = Mock(side_effect=[self.observation(), self.observation(), self.observation(True)])
        apply = Mock()
        result = workflow(observe, apply, self.ownership, self.policy, self.output, execute=True)
        self.assertEqual(result['status'], 'successful_repair', result)
        apply.assert_called_once()
        self.assertEqual(apply.call_args.args[1][-1]['op'], 'remove')
        self.assertTrue((self.output / 'action-intent.json').is_file())

    def test_plan_only_never_calls_executor(self):
        apply = Mock()
        result = workflow(lambda deadline: self.observation(), apply,
                          self.ownership, self.policy, self.output)
        self.assertEqual(result['status'], 'planned', result)
        apply.assert_not_called()

    def test_completed_workload_requires_no_action(self):
        apply = Mock()
        result = workflow(lambda deadline: self.observation(True), apply,
                          self.ownership, self.policy, self.output, execute=True)
        self.assertEqual(result['status'], 'no_action', result)
        apply.assert_not_called()

    def test_ambiguous_action_failure_is_not_retried(self):
        apply = Mock(side_effect=TimeoutError('API timeout'))
        result = workflow(lambda deadline: self.observation(), apply,
                          self.ownership, self.policy, self.output, execute=True)
        self.assertEqual(result['status'], 'execution_failure', result)
        self.assertTrue(result['requires_inspection'])
        apply.assert_called_once()
