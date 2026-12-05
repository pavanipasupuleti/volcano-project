#!/usr/bin/env python3
"""Offline diagnosis and modeled repair comparison. Never performs live repairs."""
import argparse
from copy import deepcopy
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from evaluation_diagnosis import METHODS, predict, POOL_KEY
from analyze_recovery_job import analyze_job
from diagnosis_workflow import diagnose
from recovery_candidates import build_node_candidate
from recovery_orchestrator import propose
from recovery_policy import load_policy
from resource_accounting import pod_requests
from score_diagnoser import evaluate
from simulate_recovery import simulate_additions
from validate_repair import timestamp


def feasible(evidence):
    d=diagnose(evidence)
    if d['scheduling_action']['decision']=='no_scheduling_repair':return True
    a=d.get('placement_analysis')
    return bool(a and all(a[k]['status']=='feasible' for k in ('all_remaining','minimum_group')))


def add_model_node(model, candidate, policy, active_taints):
    candidate=deepcopy(candidate)
    profile=candidate.pop('overhead_profile',None)
    # Reuse the candidate validator but apply the model transition explicitly.
    simulate_additions(model,[candidate],policy,'evaluation',active_taints)
    node=deepcopy(candidate['hypothetical_node'])
    name=node['metadata']['name']
    node['metadata'].update(uid='modeled-'+name,resourceVersion='1')
    model['nodes']['items'].append(node)
    overhead=candidate['system_overhead']
    for index in range(overhead['pods']):
        model['pods']['items'].append({'metadata':{'name':name+'-system-'+str(index),'namespace':'modeled-system',
            'ownerReferences':[{'kind':'DaemonSet','uid':profile['daemon_uids'][index] if profile else 'fixed-daemon-'+str(index)}]},
            'spec':{'nodeName':name,'containers':[{'name':'system','resources':{'requests':{
                'cpu':str(overhead['cpu_m'] if index==0 else 0)+'m',
                'memory':str(overhead['memory_bytes'] if index==0 else 0)}}}]},'status':{'phase':'Running'}})


def recovery_prediction(evidence, ownership, method, policy, reference_time):
    model=deepcopy(evidence)
    actions=[]
    result={'status':'modeled_infeasible','actions':actions,'live_execution':False}
    class ReplayClock(datetime):
        @classmethod
        def now(cls,tz=None):return timestamp(reference_time)
    try:
        if feasible(model):return dict(result,status='modeled_feasible',initially_feasible=True)
        if method=='no_action':return result
        if method=='fixed_one_node':
            # A fixed 4-CPU/8-GiB autoscaling-style policy, inheriting active faults.
            name=model['nodes']['items'][0]['metadata']['name']
            overhead=dict(cpu_m=0,memory_bytes=0,pods=0)
            for pod in model['pods']['items']:
                if pod['spec'].get('nodeName')==name and any(o.get('kind')=='DaemonSet' for o in pod['metadata'].get('ownerReferences',[])):
                    for key,value in pod_requests(pod).items():overhead[key]+=value
            workload={'cpu_m':4000-overhead['cpu_m'],'memory_bytes':8*1024**3-overhead['memory_bytes'],'pods':110-overhead['pods']}
            taints=[]
            for node in model['nodes']['items']:
                for taint in node.get('spec',{}).get('taints',[]):
                    if taint!=policy['required_simulation_taint'] and taint not in taints:taints.append(taint)
            candidate=build_node_candidate(policy,'evaluation','recovery-evaluation-fixed',workload,overhead,
                                           {'type':'kwok',POOL_KEY:'evaluation'},taints)
            add_model_node(model,candidate,policy,taints)
            actions.append({'action':'add_simulated_node','configuration':'fixed_4CPU_8Gi'})
            return dict(result,status='modeled_feasible' if feasible(model) else 'modeled_infeasible')
        if method!='evidence_driven':raise ValueError('Unknown recovery comparison')
        added_nodes=cpu=memory=0
        with patch('recovery_orchestrator.datetime',ReplayClock):
            for _ in range(policy['limits']['max_repair_actions']):
                plan=propose(model,ownership,policy)
                if plan['status']!='proposed':return dict(result,status='refused',reason=plan['reason'])
                action=plan['actions'][0]
                if action['action']=='remove_owned_test_taint':
                    node=next(n for n in model['nodes']['items'] if n['metadata']['uid']==action['node_uid'])
                    node['spec']['taints'].remove(action['taint'])
                else:
                    added_nodes+=1
                    cpu+=action['expected_workload_capacity']['cpu_m']+action['system_overhead']['cpu_m']
                    memory+=action['expected_workload_capacity']['memory_bytes']+action['system_overhead']['memory_bytes']
                    limits=policy['limits']
                    if added_nodes>limits['max_added_nodes'] or cpu>limits['max_total_added_cpu_m'] or memory>limits['max_total_added_memory_bytes']:
                        return dict(result,status='budget_exhausted')
                    add_model_node(model,action,policy,[])
                actions.append(action)
                if feasible(model):return dict(result,status='modeled_feasible')
        return dict(result,status='budget_exhausted')
    except (ValueError,KeyError,TypeError) as error:
        return dict(result,status='refused',reason=f'{type(error).__name__}: {error}')


def write_csv(path, rows, fields):
    with path.open('x',newline='') as out:
        writer=csv.DictWriter(out,fieldnames=fields);writer.writeheader();writer.writerows(rows)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--dataset',type=Path,default=ROOT/'data/v3_preliminary')
    ap.add_argument('--output',type=Path,required=True)
    args=ap.parse_args()
    folder=args.dataset
    manifest=json.loads((folder/'manifest.json').read_text())
    frozen=json.loads((folder/'freeze.json').read_text())
    for name,digest in frozen['source_sha256'].items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:raise ValueError('Frozen source changed: '+name)
    for name,digest in manifest['files_sha256'].items():
        if hashlib.sha256((folder/name).read_bytes()).hexdigest()!=digest:raise ValueError('Dataset changed: '+name)
    truths=json.loads((folder/'truth.json').read_text())
    ids=[t['run_id'] for t in truths]
    if len(ids)!=len(set(ids)) or len(ids)!=manifest['cases']:raise ValueError('Duplicate or missing truth IDs')
    if {p.stem for p in (folder/'snapshots').glob('*.json')}!=set(ids):raise ValueError('Snapshot ID coverage differs')
    if {p.stem for p in (folder/'ownership').glob('*.json')}!=set(ids):raise ValueError('Ownership ID coverage differs')
    args.output.mkdir(parents=True,exist_ok=False)
    # Predict every ID first; scoring joins to answers afterwards.
    predictions={method:{} for method in METHODS}
    repairs={method:{} for method in ('no_action','fixed_one_node','evidence_driven')}
    policy=load_policy()
    with patch('kube.kubectl',side_effect=AssertionError('Offline evaluation forbids cluster calls')):
        for rid in ids:
            e=json.loads((folder/'snapshots'/f'{rid}.json').read_text())
            ownership=json.loads((folder/'ownership'/f'{rid}.json').read_text())
            for method in METHODS:predictions[method][rid]=predict(e,method,manifest['reference_time'])
            for method in repairs:repairs[method][rid]=recovery_prediction(e,ownership,method,policy,manifest['reference_time'])
    scored={t['run_id']:('mixed_cause' if len(t['causes'])>1 else t['causes'][0],set(t['causes'])) for t in truths if t['score_causes']}
    metrics={};table=[]
    for method,by_id in predictions.items():
        if set(by_id)!=set(ids):raise ValueError('Prediction coverage differs')
        csv_rows=[]
        for rid,p in by_id.items():
            causes=p['causes'];primary=causes[0] if causes else 'unknown'
            csv_rows.append(dict(run_id=rid,diagnosed_primary=primary,diagnosed_causes='|'.join(causes),state=p['state']))
        metrics[method]=evaluate([r for r in csv_rows if r['run_id'] in scored],scored)
        state_correct=sum(by_id[t['run_id']]['state']==t['expected_state'] for t in truths)
        metrics[method]['state_accuracy']={'correct':state_correct,'total':len(truths),'accuracy':state_correct/len(truths)}
        strata={}
        for treatment in ('provided','withheld'):
            subset={t['run_id']:scored[t['run_id']] for t in truths if t['score_causes'] and t['message_treatment']==treatment}
            strata[treatment]=evaluate([r for r in csv_rows if r['run_id'] in subset],subset)['total']
        metrics[method]['message_strata']=strata
        write_csv(args.output/(method+'.csv'),csv_rows,['run_id','diagnosed_primary','diagnosed_causes','state'])
        m=metrics[method]
        table.append({'method':method,'cause_cases':len(scored),'exact_set_accuracy':m['total']['exact_accuracy'],
                      'micro_precision':m['multilabel']['micro']['precision'],'micro_recall':m['multilabel']['micro']['recall'],
                      'micro_f1':m['multilabel']['micro']['f1'],'state_accuracy':state_correct/len(truths)})
    recovery_table=[]
    eligible=[t['run_id'] for t in truths if t['recovery_eligible']]
    for method,by_id in repairs.items():
        counts={status:sum(by_id[rid]['status']==status for rid in eligible)
                for status in ('modeled_feasible','modeled_infeasible','refused','budget_exhausted')}
        recovery_table.append({'method':method,'blocked_cases':len(eligible),**counts,
                               'modeled_feasibility_rate':counts['modeled_feasible']/len(eligible)})
    report={'evaluation_kind':'preliminary synthetic snapshot benchmark', 'diagnosis':metrics,
            'recovery_comparison':recovery_table,'limitations':manifest['limitations']+[
                'Repair comparison is a counterfactual model, not observed assignment or live repair success',
                'No repair-time measurements are produced by this offline evaluation',
                'The structural summarizer is an evaluation adapter frozen before generation',
                'Cause metrics exclude 4 unsupported and 4 robustness probes; all 36 are included in state accuracy'],
            'frozen_source_sha256':frozen['source_sha256'],
            'dataset_manifest_sha256':hashlib.sha256((folder/'manifest.json').read_bytes()).hexdigest(),
            'evaluator_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    for name,value in [('metrics.json',report),('recovery_predictions.json',repairs)]:
        (args.output/name).write_text(json.dumps(value,indent=2)+'\n')
    write_csv(args.output/'diagnosis_summary.csv',table,list(table[0]))
    write_csv(args.output/'recovery_summary.csv',recovery_table,list(recovery_table[0]))
    print(json.dumps({'diagnosis_summary':table,'recovery_summary':recovery_table},indent=2))
    print('Saved:',args.output)


if __name__=='__main__':main()
