#!/usr/bin/env python3
"""Run a declared number of isolated timing repetitions; stop on any failure."""
import argparse
from datetime import datetime,timezone
import hashlib
from importlib.metadata import distributions
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--case',choices=['cpu','memory','taint','mixed','gang','healthy','unsupported'],default='mixed')
    parser.add_argument('--repeats',type=int,default=3)
    parser.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    if not 1<=args.repeats<=20:parser.error('Use 1–20 repetitions per declared campaign')
    if not args.execute:
        print(f'Review: {args.repeats} sequential {args.case} runs; stop on failure; verify owned cleanup after each. No cluster calls.')
        return 0
    if not (ROOT/'LIVE_EXPERIMENTS_PAUSED').is_file():parser.error('Keep the global pause in place')
    output=args.output.resolve();output.mkdir(parents=True,exist_ok=False)
    source=list((ROOT/'src').glob('*.py'))+[ROOT/'scripts/run_recovery_smoke.py',Path(__file__),
           ROOT/'scripts/bootstrap_local_cluster.sh',ROOT/'deploy/recovery-policy.json',
           ROOT/'deploy/kind-volcano.yaml',ROOT/'deploy/kwok-nodes.yaml',
           ROOT/'deploy/kwok-node-initialize.json',ROOT/'deploy/volcano-scheduler.conf',
           ROOT/'requirements-dashboard.txt',ROOT/'requirements-lock-macos-arm64-py312.txt']
    report={'schema_version':1,'started_at':datetime.now(timezone.utc).isoformat(),'case':args.case,
            'planned_repetitions':args.repeats,'status':'running','runs':[],
            'scope':'Live Kubernetes/Volcano with simulated KWOK nodes; scheduling observations only',
            'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in source}}
    def save():
        p=output/'campaign.json';tmp=p.with_suffix('.tmp')
        with tmp.open('w') as f:json.dump(report,f,indent=2);f.flush();os.fsync(f.fileno())
        tmp.replace(p)
    def stop(reason):
        report.update(status='stopped_on_failure',failure_reason=str(reason),
                      finished_at=datetime.now(timezone.utc).isoformat())
        save()
        print('Campaign stopped:',reason,flush=True)
    save()
    def capture(command):
        proc=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=30)
        return {'command':command,'returncode':proc.returncode,'stdout':proc.stdout,'stderr':proc.stderr}
    env={'python':sys.version,'platform':platform.platform(),'machine':platform.machine(),
         'packages':sorted([{'name':d.metadata['Name'],'version':d.version} for d in distributions()],key=lambda d:d['name'].lower()),
         'commands':[]}
    for cmd in (['git','rev-parse','HEAD'],['kubectl','--context','kind-volcano-project','version','-o','json'],
                ['kind','version'],['docker','version','--format','{{json .}}'],
                ['helm','version','--short'],['helm','list','--namespace','volcano-system','--output','json']):
        try:env['commands'].append(capture(cmd))
        except (OSError,subprocess.TimeoutExpired) as e:env['commands'].append({'command':cmd,'error':str(e)})
    for name,namespace in (('volcano-scheduler','volcano-system'),('kwok-controller','kube-system')):
        entry=capture(['kubectl','--context','kind-volcano-project','get','deployment',name,'-n',namespace,'-o','json','--request-timeout=10s'])
        if entry['returncode']!=0:
            stop(f'Could not capture {name} deployment: {entry["stderr"]}')
            return 1
        deployment=json.loads(entry['stdout']);spec=deployment['spec']['template']['spec']
        env[name]={'images':[c['image'] for c in spec['containers']],
                   'arguments':[c.get('args',[]) for c in spec['containers']],
                   'configmaps':{}}
        for volume in spec.get('volumes',[]):
            if 'configMap' in volume:
                config=volume['configMap']['name']
                data=capture(['kubectl','--context','kind-volcano-project','get','configmap',config,'-n',namespace,'-o','json','--request-timeout=10s'])
                if data['returncode']!=0:
                    stop(f'Could not capture configmap {config}: {data["stderr"]}')
                    return 1
                env[name]['configmaps'][config]=json.loads(data['stdout']).get('data',{})
    (output/'environment.json').write_text(json.dumps(env,indent=2)+'\n')
    for index in range(1,args.repeats+1):
        for name,digest in report['source_sha256'].items():
            try:
                unchanged=hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest
            except OSError:
                unchanged=False
            if not unchanged:
                stop('Source changed or disappeared during campaign: '+name)
                return 1
        run_parent=output/'runs'/f'{index:02d}'
        command=[sys.executable,str(ROOT/'scripts/run_recovery_smoke.py'),'--case',args.case,'--timing','--output-parent',str(run_parent),'--execute']
        row={'repetition':index,'status':'running','log':f'run-{index:02d}.log'}
        report['runs'].append(row);save()
        print(f'Starting repetition {index}/{args.repeats}: {args.case}',flush=True)
        with (output/row['log']).open('x') as log:
            proc=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,
                                env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
        results=list(run_parent.glob('connected-smoke-*/result.json'))
        row.update(returncode=proc.returncode,status='completed' if proc.returncode==0 else 'failed')
        if len(results)==1:
            row['result']=str(results[0].relative_to(output))
            result=json.loads(results[0].read_text())
            row['outcome']=result['status'];row['cleanup']=result['cleanup']
            timing=result.get('timings',{})
            print(f"Outcome: {result['status']}; cleanup: {result['cleanup']}; workflow: {timing.get('workflow_wall_s')} s",flush=True)
        if proc.returncode!=0 or len(results)!=1:
            report['status']='stopped_on_failure';save()
            print('Stopped. Preserve the campaign log and session journal.',flush=True)
            return 1
        save()
    report['status']='completed';report['finished_at']=datetime.now(timezone.utc).isoformat();save()
    print('Campaign completed:',output,flush=True)
    return 0


if __name__=='__main__':raise SystemExit(main())
