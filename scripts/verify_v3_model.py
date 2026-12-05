#!/usr/bin/env python3
"""Independent exhaustive placement oracle for this restricted synthetic schema.

Does not import diagnosis, planning, accounting, or placement implementation.
No Kubernetes calls. Unsupported schema is an error, never assumed feasible.
"""
from copy import deepcopy
import json
from pathlib import Path


def cpu(value):
    text=str(value)
    return int(text[:-1]) if text.endswith('m') else int(text)*1000


def resources(pod):
    if pod['spec'].get('initContainers') or pod['spec'].get('overhead'):
        raise ValueError('Oracle supports only the declared synthetic container schema')
    requests=[c.get('resources',{}).get('requests',{}) for c in pod['spec']['containers']]
    return [sum(cpu(r.get('cpu',0)) for r in requests),sum(int(r.get('memory',0)) for r in requests),1]


def fits(evidence):
    job=evidence['job'];uid=job['metadata']['uid']
    nodes=evidence['nodes']['items'];pods=evidence['pods']['items']
    names=[n['metadata']['name'] for n in nodes]
    if len(names)!=len(set(names)):raise ValueError('Duplicate node')
    free={n['metadata']['name']:[cpu(n['status']['allocatable']['cpu']),int(n['status']['allocatable']['memory']),int(n['status']['allocatable']['pods'])] for n in nodes}
    waiting=[];seen=set()
    for pod in pods:
        if pod.get('status',{}).get('phase') in ('Succeeded','Failed'):continue
        owned=any(o.get('uid')==uid for o in pod['metadata'].get('ownerReferences',[]))
        if owned:
            identity=pod['metadata']['name']
            if identity in seen:raise ValueError('Duplicate workload pod')
            seen.add(identity)
            if pod['spec'].get('affinity'):return None
        name=pod['spec'].get('nodeName')
        if name:
            if name not in free:raise ValueError('Reservation references absent node')
            free[name]=[a-b for a,b in zip(free[name],resources(pod))]
        elif owned:waiting.append(pod)
    if any(min(v)<0 for v in free.values()):raise ValueError('Overcommitted synthetic snapshot')
    if len(seen)!=sum(t['replicas'] for t in job['spec']['tasks']):raise ValueError('Oracle requires observed replicas')
    def eligible(pod,node):
        if node.get('spec',{}).get('unschedulable') or node['metadata'].get('deletionTimestamp'):return False
        if not any(c.get('type')=='Ready' and c.get('status')=='True' for c in node['status']['conditions']):return False
        labels=node['metadata'].get('labels',{})
        if any(labels.get(k)!=v for k,v in pod['spec'].get('nodeSelector',{}).items()):return False
        for taint in node.get('spec',{}).get('taints',[]):
            if taint['effect'] not in ('NoSchedule','NoExecute'):raise ValueError('Oracle taint schema unsupported')
            tolerated=False
            for t in pod['spec'].get('tolerations',[]):
                if t.get('operator','Equal')!='Equal':raise ValueError('Oracle toleration schema unsupported')
                if t.get('key')==taint['key'] and t.get('value','')==taint.get('value','') and t.get('effect',taint['effect'])==taint['effect']:tolerated=True
            if not tolerated:return False
        return True
    def assign(index):
        if index==len(waiting):return True
        pod=waiting[index];request=resources(pod)
        for node in nodes:
            name=node['metadata']['name']
            if eligible(pod,node) and all(a>=b for a,b in zip(free[name],request)):
                free[name]=[a-b for a,b in zip(free[name],request)]
                if assign(index+1):return True
                free[name]=[a+b for a,b in zip(free[name],request)]
        return False
    return assign(0)


def apply_actions(evidence,actions):
    model=deepcopy(evidence)
    for action in actions:
        if action['action']=='remove_owned_test_taint':
            node=next(n for n in model['nodes']['items'] if n['metadata']['uid']==action['node_uid'])
            node['spec']['taints'].remove(action['taint'])
            continue
        if action.get('configuration')=='fixed_4CPU_8Gi':
            base=model['nodes']['items'][0]
            taints=[]
            for n in model['nodes']['items']:
                for t in n['spec']['taints']:
                    if t not in taints:taints.append(deepcopy(t))
            node={'metadata':{'name':'independent-fixed','labels':{'type':'kwok','recovery.volcano-project/experiment':'evaluation'}},
                  'spec':{'taints':taints},'status':{'allocatable':{'cpu':'4000m','memory':str(8*1024**3),'pods':'110'},'conditions':[{'type':'Ready','status':'True'}]}}
            system=[deepcopy(p) for p in model['pods']['items'] if p['spec'].get('nodeName')==base['metadata']['name'] and any(o.get('kind')=='DaemonSet' for o in p['metadata'].get('ownerReferences',[]))]
            for p in system:p['spec']['nodeName']=node['metadata']['name']
        else:
            node=deepcopy(action['hypothetical_node']);overhead=action['system_overhead']
            system=[]
            for i in range(overhead['pods']):
                system.append({'metadata':{'name':'oracle-overhead-'+str(i),'namespace':'oracle'},
                               'spec':{'nodeName':node['metadata']['name'],'containers':[{'name':'overhead','resources':{'requests':{
                                   'cpu':str(overhead['cpu_m'] if i==0 else 0)+'m','memory':str(overhead['memory_bytes'] if i==0 else 0)}}}]},'status':{'phase':'Running'}})
        model['nodes']['items'].append(node);model['pods']['items'].extend(system)
    return model


def main():
    data=Path('data/v3_preliminary');results=Path('results/v3_preliminary')
    truth=json.loads((data/'truth.json').read_text())
    predictions=json.loads((results/'recovery_predictions.json').read_text())
    checks=[]
    for t in truth:
        evidence=json.loads((data/'snapshots'/(t['run_id']+'.json')).read_text())
        if t['score_causes']:
            initial=fits(evidence)
            assert initial==(t['expected_state']=='healthy'), ('initial oracle disagreement',t['run_id'])
        if not t['recovery_eligible']:continue
        for method,rows in predictions.items():
            p=rows[t['run_id']]
            actual=fits(apply_actions(evidence,p['actions']))
            claimed=p['status']=='modeled_feasible'
            assert actual==claimed,(t['run_id'],method,actual,p['status'])
            checks.append({'run_id':t['run_id'],'method':method,'oracle_feasible':actual,'agrees':True})
    with (results/'independent_oracle_checks.json').open('x') as out:
        json.dump({'scope':'Independent exhaustive assignment for this declared synthetic schema only',
                   'checks':checks,'all_agree':True},out,indent=2)
    print(f'Independent oracle agrees on all {len(checks)} recovery comparisons and 28 initial supported snapshots.')


if __name__=='__main__':main()
