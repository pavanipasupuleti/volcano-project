"""Acceptance checks for evidence-selected capacity and mixed recovery."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from test_analyze_recovery_job import fixture
from recovery_orchestrator import propose, run
from recovery_policy import load_policy


class ConnectedRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.policy = load_policy()
        self.evidence = fixture(replicas=1, minimum=1, capacity='4')
        e = self.evidence
        e.update(context=self.policy['context'], namespace='test')
        self.key = self.policy['experiment_label_key']
        node = e['nodes']['items'][0]
        node['metadata'].update(uid='node-uid', resourceVersion='1', annotations={'kwok.x-k8s.io/node':'fake'})
        node['metadata']['labels'].update({self.key:'experiment','type':'kwok','recovery.volcano-project/demo-run':'owner'})
        node['spec']['taints'] = [deepcopy(self.policy['required_simulation_taint'])]
        for spec in (e['job']['spec']['tasks'][0]['template']['spec'], e['pods']['items'][0]['spec']):
            spec.update(nodeSelector={self.key:'experiment','type':'kwok'}, tolerations=[deepcopy(self.policy['required_simulation_taint'])])
            spec['containers'][0]['resources']['requests'].update(cpu='16', memory='32Mi')
        e['pods']['items'].append({'metadata':{'name':'daemon','namespace':'kube-system','ownerReferences':[{'kind':'DaemonSet','uid':'daemon-uid'}]},
                                  'spec':{'nodeName':'node-a','containers':[{'name':'daemon','resources':{'requests':{'cpu':'100m','memory':'16Mi'}}}]},
                                  'status':{'phase':'Running'}})
        self.ownership = []
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name) / 'workflow'

    def observe(self, deadline=None):
        e = deepcopy(self.evidence)
        stamp = datetime.now(timezone.utc).isoformat()
        e.update(collection_started_at=stamp, collection_finished_at=stamp)
        return e

    def fault(self, owned=True):
        taint = deepcopy(self.policy['removable_taints'][0])
        self.evidence['nodes']['items'][0]['spec']['taints'].append(taint)
        if owned:
            self.ownership.append(dict(node='node-a', uid='node-uid', taint=taint, added_by='owner'))

    def apply(self, action, evidence, deadline):
        if action['action'] == 'remove_owned_test_taint':
            self.evidence['nodes']['items'][0]['spec']['taints'].remove(action['taint'])
        else:
            node = deepcopy(action['hypothetical_node'])
            node['metadata'].update(uid='new-node', resourceVersion='1')
            self.evidence['nodes']['items'].append(node)
            pod = self.evidence['pods']['items'][0]
            pod['spec']['nodeName'] = node['metadata']['name']
            pod['status']['phase'] = 'Succeeded'

    def executor(self):
        return Mock(ownership=self.ownership, apply=Mock(side_effect=self.apply))

    def test_capacity_selected_from_observations(self):
        plan = propose(self.observe(), [], self.policy)
        self.assertEqual(plan['status'], 'proposed')
        self.assertEqual(plan['actions'][0]['action'], 'add_simulated_node')
        self.assertEqual(plan['actions'][0]['system_overhead']['cpu_m'], 100)

    def test_mixed_reobserves_after_each_action(self):
        self.fault()
        executor = self.executor()
        result = run(self.observe, executor, self.policy, self.folder, execute=True)
        self.assertEqual(result['status'], 'successful_repair', result)
        self.assertEqual([c.args[0]['action'] for c in executor.apply.call_args_list],
                         ['remove_owned_test_taint','add_simulated_node'])
        self.assertEqual(result['action_count'], 2)

    def test_injected_answer_does_not_change_plan(self):
        first = propose(self.observe(), [], self.policy)['actions']
        self.evidence['injected_cause'] = 'healthy'
        self.assertEqual(first, propose(self.observe(), [], self.policy)['actions'])

    def test_unowned_taint_cannot_be_bypassed_by_capacity(self):
        self.fault(owned=False)
        executor = self.executor()
        result = run(self.observe, executor, self.policy, self.folder, execute=True)
        self.assertEqual(result['status'], 'refused')
        executor.apply.assert_not_called()

    def test_no_action_for_completed_job(self):
        self.evidence['pods']['items'][0]['status']['phase'] = 'Succeeded'
        self.evidence['pods']['items'][0]['spec']['nodeName'] = 'node-a'
        executor = self.executor()
        result = run(self.observe, executor, self.policy, self.folder, execute=True)
        self.assertEqual(result['status'], 'no_action')
        executor.apply.assert_not_called()

    def test_stale_observation_refused(self):
        evidence = self.observe()
        stamp = (datetime.now(timezone.utc)-timedelta(minutes=2)).isoformat()
        evidence.update(collection_started_at=stamp, collection_finished_at=stamp)
        executor = self.executor()
        result = run(lambda deadline:evidence, executor, self.policy, self.folder, execute=True)
        self.assertEqual(result['status'], 'refused')
        executor.apply.assert_not_called()

    def test_ambiguous_api_failure_is_not_retried(self):
        executor = self.executor()
        executor.apply.side_effect = TimeoutError('ambiguous create')
        result = run(self.observe, executor, self.policy, self.folder, execute=True)
        self.assertEqual(result['status'], 'execution_failure')
        executor.apply.assert_called_once()

    def test_dry_run_does_not_execute(self):
        executor = self.executor()
        result = run(self.observe, executor, self.policy, self.folder)
        self.assertEqual(result['status'], 'planned')
        executor.apply.assert_not_called()

    def test_budget_prevents_partial_mixed_plan(self):
        self.fault()
        self.policy['limits']['max_repair_actions'] = 1
        executor = self.executor()
        result = run(self.observe, executor, self.policy, self.folder, execute=True)
        self.assertEqual(result['status'], 'refused')
        executor.apply.assert_not_called()

    def test_memory_shortage_uses_capacity_planner(self):
        for spec in (self.evidence['job']['spec']['tasks'][0]['template']['spec'], self.evidence['pods']['items'][0]['spec']):
            spec['containers'][0]['resources']['requests'].update(cpu='1',memory='16Gi')
        plan = propose(self.observe(), [], self.policy)
        self.assertEqual(plan['status'], 'proposed', plan)
        self.assertGreater(plan['actions'][0]['expected_workload_capacity']['memory_bytes'], 8*1024**3)

    def test_interrupt_during_action_records_failure_without_retry(self):
        executor = self.executor()
        executor.apply.side_effect = KeyboardInterrupt()
        result = run(self.observe, executor, self.policy, self.folder, execute=True)
        self.assertEqual(result['status'], 'execution_failure')
        executor.apply.assert_called_once()
