"""Opt-in instrumentation around the frozen single-process recovery workflow.

The source used for v3 predictions is unchanged. Temporary call wrappers are
restored even on failure. This adapter is restricted to a single-thread CLI.
"""
import json
import os
from pathlib import Path
import threading
from time import monotonic

import recovery_orchestrator as core


def run_timed(observe, executor, policy, folder, *, execute=False, submitted_at=None):
    if threading.current_thread() is not threading.main_thread() or threading.active_count()!=1:
        raise RuntimeError('Timing adapter requires an isolated single-thread CLI process')
    started=monotonic()
    totals={name:0.0 for name in ('observation_s','validation_observation_s','diagnosis_s',
                                 'planning_exclusive_s','validation_compute_s','action_s')}
    trace=[]; actions=[]
    expect_validation=False
    in_validation=False
    first_detection=first_action=last_action_end=assignment_seen=None
    confirmed={'nodes':0,'cpu_m':0,'memory_bytes':0}
    original_propose,original_diagnose=core.propose,core.diagnose

    def event(stage,start,end,outcome):
        trace.append({'stage':stage,'start_offset_s':start-started,'end_offset_s':end-started,
                      'duration_s':end-start,'outcome':outcome})

    def observed(deadline):
        nonlocal assignment_seen
        stage='validation_observation_s' if expect_validation else 'observation_s'
        before=monotonic();outcome='error'
        try:
            evidence=observe(deadline)
            job=evidence['job'];meta=job['metadata']
            pods=[p for p in evidence['pods']['items'] if p['metadata'].get('namespace')==meta['namespace']
                  and any(o.get('uid')==meta['uid'] for o in p['metadata'].get('ownerReferences',[]))]
            expected=sum(t['replicas'] for t in job['spec']['tasks'])
            if assignment_seen is None and expected>0 and len(pods)==expected and all(p['spec'].get('nodeName') for p in pods):
                assignment_seen=monotonic()
            outcome='returned'
            return evidence
        finally:
            end=monotonic();totals[stage]+=end-before;event(stage,before,end,outcome)

    def diagnosed(evidence):
        nonlocal first_detection
        before=monotonic();outcome='error'
        try:
            result=original_diagnose(evidence)
            if first_detection is None and result['status']=='blocked_under_supported_checks':
                first_detection=monotonic()
            outcome='returned'
            return result
        finally:
            end=monotonic()
            if not in_validation:totals['diagnosis_s']+=end-before
            event('validation_nested_diagnosis' if in_validation else 'diagnosis_s',before,end,outcome)

    def proposed(evidence,ownership,settings):
        nonlocal expect_validation,in_validation
        validating=expect_validation
        in_validation=validating
        diag_before=totals['diagnosis_s']
        before=monotonic();outcome='error'
        try:
            result=original_propose(evidence,ownership,settings)
            expect_validation=not validating and result['status']=='proposed'
            outcome=result['status']
            return result
        finally:
            end=monotonic()
            if validating:totals['validation_compute_s']+=end-before
            else:totals['planning_exclusive_s']+=max(0.0,end-before-(totals['diagnosis_s']-diag_before))
            event('validation_compute_s' if validating else 'proposal_including_diagnosis',before,end,outcome)
            in_validation=False

    class TimedExecutor:
        @property
        def ownership(self):return executor.ownership
        def apply(self,action,evidence,deadline):
            nonlocal first_action,last_action_end
            before=monotonic();outcome='error'
            if first_action is None:first_action=before
            try:
                value=executor.apply(action,evidence,deadline)
                outcome='returned_verified'
                if action['action']=='add_simulated_node':
                    confirmed['nodes']+=1
                    for key in ('cpu_m','memory_bytes'):
                        confirmed[key]+=action['expected_workload_capacity'][key]+action['system_overhead'][key]
                return value
            finally:
                end=monotonic();last_action_end=end;totals['action_s']+=end-before
                actions.append({'action':action['action'],'duration_s':end-before,'outcome':outcome})
                event('action_s',before,end,outcome)

    try:
        core.propose,core.diagnose=proposed,diagnosed
        result=core.run(observed,TimedExecutor(),policy,folder,execute=execute)
    finally:
        core.propose,core.diagnose=original_propose,original_diagnose
    ended=monotonic()
    def difference(end,start):return None if end is None or start is None else max(0.0,end-start)
    metrics={'schema_version':1,'clock':'time.monotonic','unit':'seconds',
             'stages':totals,'workflow_wall_s':ended-started,
             'other_workflow_s':max(0.0,ended-started-sum(totals.values())),
             'workflow_start_to_detection_s':difference(first_detection,started),
             'submission_to_detection_s':difference(first_detection,submitted_at),
             'submission_to_assignment_observed_s':difference(assignment_seen,submitted_at),
             'detection_to_first_action_s':difference(first_action,first_detection),
             'first_action_to_assignment_observed_s':difference(assignment_seen,first_action),
             'last_action_return_to_assignment_observed_s':difference(assignment_seen,last_action_end),
             'detection_to_assignment_observed_s':difference(assignment_seen,first_detection),
             'assignment_observed':assignment_seen is not None,
             'confirmed_added_capacity':confirmed,'action_attempts':actions,'trace':trace,
             'application_ready_s':None,'application_completion_s':None,
             'definitions':{
                 'submission':'Immediately before the Job create request; includes create/admission delays',
                 'diagnosis_s':'Sum of primary diagnosis computation; revalidation diagnosis is included in validation_compute_s',
                 'planning_exclusive_s':'Primary proposal wall time less its nested diagnosis time',
                 'validation_compute_s':'Fresh proposal computation including its nested diagnosis, excluding evidence I/O',
                 'action_s':'Executor wall time, including API calls, node initialization and action verification',
                 'assignment':'First outer observation with nodeName on every owned replica; polling upper bound, not exact scheduler binding time',
                 'trace':'Proposal and nested diagnosis intervals overlap; sum the stages dictionary, not trace durations',
                 'null':'Not observed or not applicable; never substitute zero for missing outcomes'}}
    with (Path(folder)/'timings.json').open('x') as out:
        json.dump(metrics,out,indent=2);out.flush();os.fsync(out.fileno())
    return dict(result,timings=metrics)
