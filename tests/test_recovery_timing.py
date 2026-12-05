"""Timing must preserve decisions, restore hooks, and keep missing outcomes null."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import test_connected_recovery as fixtures
import recovery_orchestrator as core
from recovery_timing import run_timed


class TimingTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.ConnectedRecoveryTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.original=(core.propose,core.diagnose)

    def test_mixed_decisions_preserved_and_stages_do_not_double_count(self):
        f=self.fixture;f.fault();executor=f.executor()
        result=run_timed(f.observe,executor,f.policy,f.folder,execute=True)
        self.assertEqual(result['status'],'successful_repair')
        self.assertEqual(result['action_count'],2)
        timing=result['timings']
        self.assertEqual(timing['confirmed_added_capacity']['nodes'],1)
        self.assertTrue(timing['assignment_observed'])
        self.assertGreaterEqual(timing['workflow_wall_s'],sum(timing['stages'].values()))
        self.assertTrue(all(x>=0 for x in timing['stages'].values()))
        self.assertEqual((core.propose,core.diagnose),self.original)

    def test_failed_action_is_timed_without_claiming_assignment(self):
        f=self.fixture;executor=f.executor();executor.apply.side_effect=TimeoutError('ambiguous API')
        result=run_timed(f.observe,executor,f.policy,f.folder,execute=True)
        self.assertEqual(result['status'],'execution_failure')
        self.assertEqual(result['timings']['action_attempts'][0]['outcome'],'error')
        self.assertIsNone(result['timings']['first_action_to_assignment_observed_s'])
        self.assertEqual(result['timings']['confirmed_added_capacity']['nodes'],0)
        self.assertEqual((core.propose,core.diagnose),self.original)
        executor.apply.assert_called_once()

    def test_no_action_does_not_claim_zero_second_repair(self):
        f=self.fixture
        f.evidence['pods']['items'][0]['spec']['nodeName']='node-a'
        f.evidence['pods']['items'][0]['status']['phase']='Succeeded'
        executor=f.executor()
        result=run_timed(f.observe,executor,f.policy,f.folder,execute=True)
        self.assertEqual(result['status'],'no_action')
        self.assertIsNone(result['timings']['first_action_to_assignment_observed_s'])
        self.assertIsNone(result['timings']['workflow_start_to_detection_s'])
        executor.apply.assert_not_called()
