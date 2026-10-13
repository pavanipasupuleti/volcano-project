import argparse
import csv
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'framework'))
import config
import run_batch
import run_scenario
import baseline_detector


class FrameworkTests(unittest.TestCase):
    def setUp(self):
        self.scenario = config.catalog_by_name()['healthy-01']

    def test_events_exclude_previous_pod_instance(self):
        events = [{'involvedObject': {'name': 'same', 'uid': uid},
                   'reason': 'FailedScheduling'} for uid in ['old', 'current']]
        with patch.object(run_scenario, 'kubectl_json', return_value={'items': events}):
            result = run_scenario.failed_scheduling_events([
                {'metadata': {'name': 'same', 'uid': 'current'}}])
        self.assertEqual(result, [events[1]])

    def test_cleanup_on_interrupt(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(run_scenario, 'apply_and_wait', side_effect=KeyboardInterrupt), \
                 patch.object(run_scenario, 'cleanup', return_value='') as cleanup:
                with self.assertRaises(KeyboardInterrupt):
                    run_scenario.run_scenario(self.scenario, 'test', 1,
                                              Path(folder)/'runs.csv', Path(folder))
                cleanup.assert_called_once_with(self.scenario)

    def test_teardown_on_runner_exception(self):
        scenario = config.catalog_by_name()['taint-01']
        args = argparse.Namespace(wait=1, output_csv=Path('unused'), raw_dir=Path('unused'))
        with patch.object(run_batch, 'run_script', return_value=True) as script, \
             patch.object(run_scenario, 'run_scenario', side_effect=ValueError('test')):
            with self.assertRaises(ValueError):
                run_batch.run_one(scenario, 'test', args)
            self.assertEqual(script.call_count, 2)
            self.assertEqual(script.call_args.args[0], scenario.teardown_script)

    def test_failed_teardown_stops_batch(self):
        scenario = config.catalog_by_name()['taint-01']
        with patch.object(run_batch, 'run_script', return_value=False):
            with self.assertRaisesRegex(RuntimeError, 'TEARDOWN FAILED'):
                run_batch.run_one(scenario, 'test', argparse.Namespace(
                    wait=1, output_csv=Path('unused'), raw_dir=Path('unused')))

    def test_duplicate_evidence_rejected_before_cluster_calls(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'test.json').write_text('{}')
            with patch.object(run_scenario, 'apply_and_wait') as apply:
                with self.assertRaisesRegex(ValueError, 'already exists'):
                    run_scenario.run_scenario(self.scenario, 'test', 1, root/'runs.csv', root)
                apply.assert_not_called()

    def test_mismatched_csv_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'runs.csv').write_text('old,schema\n')
            with self.assertRaisesRegex(ValueError, 'schema'):
                run_scenario.run_scenario(self.scenario, 'test', 1, root/'runs.csv', root)

    def test_invalid_run_id_does_not_run_fault_setup(self):
        scenario = config.catalog_by_name()['taint-01']
        args = argparse.Namespace(wait=1, output_csv=Path('unused'), raw_dir=Path('unused'))
        with patch.object(run_batch, 'run_script') as script:
            with self.assertRaises(ValueError):
                run_batch.run_one(scenario, '../invalid', args)
            script.assert_not_called()

    def test_workload_cleanup_failure_stops_execution(self):
        args = argparse.Namespace(wait=1, output_csv=Path('unused'), raw_dir=Path('unused'))
        with patch.object(run_scenario, 'run_scenario',
                          return_value={'run_error': '', 'cleanup_error': 'API failure'}):
            with self.assertRaisesRegex(RuntimeError, 'CLEANUP FAILED'):
                run_batch.run_one(self.scenario, 'test', args)

    def test_cli_rejects_nonpositive_settings(self):
        for parse, args in [(run_scenario.parse_args, ['healthy-01', '--wait', '0']),
                            (run_batch.parse_args, ['--max-failures', '0'])]:
            with self.assertRaises(SystemExit) as error:
                parse(args)
            self.assertEqual(error.exception.code, 2)

    def test_single_run_uses_fault_lifecycle(self):
        with patch.object(run_batch, 'run_one', return_value=0) as run, \
             patch.object(Path, 'mkdir'):
            self.assertEqual(run_scenario.main(['taint-01']), 0)
            self.assertEqual(run.call_args.args[0].name, 'taint-01')

    def test_baseline_rejects_failed_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with (root/'runs.csv').open('w', newline='') as file:
                writer = csv.DictWriter(file, fieldnames=config.RUN_FIELDS)
                writer.writeheader()
                writer.writerow({'scheduled': 'False', 'injected_cause': 'healthy',
                                 'run_error': 'API unavailable'})
            self.assertEqual(baseline_detector.main(['--input', str(root/'runs.csv'),
                                                   '--output', str(root/'out.csv')]), 1)
            self.assertFalse((root/'out.csv').exists())

if __name__ == '__main__':
    unittest.main()
