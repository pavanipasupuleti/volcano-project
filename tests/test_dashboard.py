"""Dashboard reads stay explicit; UI reruns must not silently launch recovery."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'dashboard'))
import services as api


class DashboardTests(unittest.TestCase):
    def test_cluster_reads_are_explicit_and_read_only(self):
        with patch.object(api,'kubectl_json',return_value={'items':[]}) as call:
            result=api.cluster_snapshot()
        self.assertEqual(len(call.call_args_list),3)
        for invocation in call.call_args_list:
            self.assertEqual(invocation.args[0],'get')
            self.assertEqual(invocation.kwargs['scope'].context,api.context())
        self.assertTrue(call.call_args_list[1].kwargs['all_namespaces'])
        self.assertIn('observed_at',result)

    def test_api_failure_is_not_an_empty_cluster(self):
        with patch.object(api,'kubectl_json',side_effect=RuntimeError('API down')):
            with self.assertRaisesRegex(RuntimeError,'API down'): api.cluster_snapshot()

    def test_unknown_case_never_launches(self):
        with patch.object(api.subprocess,'Popen') as process:
            with self.assertRaises(ValueError): api.start_recovery('mixed; anything')
            process.assert_not_called()

    def test_active_journal_overrides_recorded_cleanup_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            run=root/'outputs'/'connected-smoke-f9181da58c16'
            run.mkdir(parents=True)
            (run/'result.json').write_text(json.dumps({
                'case':'cpu','status':'execution_failure','cleanup':'verified'}))
            safety=root/'outputs'/'experiment-safety'
            safety.mkdir()
            (safety/'owner.active.json').write_text(json.dumps({
                'namespace':'recovery-smoke-f9181da58c16'}))
            with patch.object(api,'ROOT',root),patch.object(api,'settings',return_value={
                'campaign':'outputs/campaign','jobs':'outputs/dashboard-runs'}):
                row=api.recovery_runs()[0]
            self.assertEqual(row['cleanup'],'unverified_safety_journal')
            self.assertIn('could not be confirmed',row['cleanup_reason'])

    def test_blocking_journal_prevents_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'LIVE_EXPERIMENTS_PAUSED').touch()
            with patch.object(api,'ROOT',root),patch.object(api,'settings',return_value={'jobs':'outputs/dashboard-runs'}),\
                 patch.object(api,'policy',return_value={'context':'test'}),patch.object(api,'context',return_value='test'),\
                 patch.object(api,'journal_paths',return_value=[root/'unresolved.active.json']),patch.object(api.subprocess,'Popen') as process:
                with self.assertRaisesRegex(RuntimeError,'unresolved'): api.start_recovery('mixed')
                process.assert_not_called()

    def test_second_dashboard_execution_prevents_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'LIVE_EXPERIMENTS_PAUSED').touch()
            with patch.object(api,'ROOT',root),patch.object(api,'settings',return_value={'jobs':'outputs/dashboard-runs'}),\
                 patch.object(api,'policy',return_value={'context':'test'}),patch.object(api,'context',return_value='test'),\
                 patch.object(api,'dashboard_jobs',return_value=[{'status':'running'}]),patch.object(api.subprocess,'Popen') as process:
                with self.assertRaisesRegex(RuntimeError,'existing'): api.start_recovery('mixed')
                process.assert_not_called()

    def test_streamlit_pages_do_not_launch_jobs_on_render(self):
        from streamlit.testing.v1 import AppTest
        node={'metadata':{'name':'kwok-test','annotations':{'kwok.x-k8s.io/node':'fake'}},
              'status':{'conditions':[{'type':'Ready','status':'True'}],
                        'allocatable':{'cpu':'4','memory':'8Gi','pods':'110'}},'spec':{'taints':[]}}
        infra={'metadata':{'name':'system-pod','namespace':'kube-system'},
               'spec':{'nodeName':'kwok-test','containers':[{'name':'pause','resources':{'requests':{'cpu':'250m','memory':'64Mi'}}}]},
               'status':{'phase':'Running','containerStatuses':[{'name':'pause','ready':True}]}}
        workload={'metadata':{'name':'workload-pod','namespace':'default'},
                  'spec':{'nodeName':'kwok-test','containers':[{'name':'worker','resources':{'requests':{'cpu':'1','memory':'512Mi'}}}]},
                  'status':{'phase':'Pending','containerStatuses':[{'name':'worker','ready':False,
                    'state':{'waiting':{'reason':'Unschedulable'}}}]}}
        snapshot={'context':'test','observed_at':'2026-12-04T00:00:00Z','nodes':{'items':[node]},
                  'pods':{'items':[infra,workload]},'jobs':{'items':[]}}
        with patch.object(api,'cluster_snapshot',return_value=snapshot),patch.object(api.subprocess,'Popen') as process:
            app=AppTest.from_file(str(ROOT/'dashboard/app.py')).run(timeout=15)
            self.assertFalse(list(app.exception))
            for page in ['Jobs','Recovery','Cluster','Experiments','Datasets']:
                app.sidebar.radio[0].set_value(page).run(timeout=15)
                self.assertFalse(list(app.exception),page)
            for dataset in api.settings()['datasets']:
                app.selectbox[0].select(dataset).run(timeout=15)
                self.assertFalse(list(app.exception),dataset)
            process.assert_not_called()


if __name__=='__main__':unittest.main()
