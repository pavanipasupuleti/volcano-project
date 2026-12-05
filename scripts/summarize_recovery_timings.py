#!/usr/bin/env python3
"""Summarize a declared live campaign without dropping failures or missing runs."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import statistics

STAGES=('observation_s','validation_observation_s','diagnosis_s','planning_exclusive_s','validation_compute_s','action_s')
EXTRA=('workflow_wall_s','other_workflow_s','submission_to_detection_s','detection_to_assignment_observed_s',
       'first_action_to_assignment_observed_s','last_action_return_to_assignment_observed_s',
       'setup_s','cleanup_s','experiment_wall_s')


def summarize(campaign, output):
    manifest=json.loads((campaign/'campaign.json').read_text())
    if manifest['status'] not in ('completed','stopped_on_failure'):raise ValueError('Campaign is incomplete')
    repetitions=[r['repetition'] for r in manifest['runs']]
    if repetitions!=list(range(1,len(repetitions)+1)):raise ValueError('Missing or duplicate repetition IDs')
    if manifest['status']=='completed' and len(repetitions)!=manifest['planned_repetitions']:raise ValueError('Incomplete completed campaign')
    rows=[]
    for record in manifest['runs']:
        row={'repetition':record['repetition'],'case':manifest['case'],'result_available':False,
             'status':'launcher_failure','cleanup':'unknown','returncode':record['returncode']}
        if record.get('result'):
            source=(campaign/record['result']).resolve()
            if not source.is_relative_to(campaign.resolve()):raise ValueError('Result path escapes campaign')
            data=json.loads(source.read_text());t=data.get('timings',{})
            row.update(run_id=source.parent.name,result_available=True,status=data['status'],cleanup=data['cleanup'],
                       action_count=data.get('action_count'),confirmed_added_nodes=t.get('confirmed_added_capacity',{}).get('nodes'),
                       confirmed_added_cpu_m=t.get('confirmed_added_capacity',{}).get('cpu_m'),
                       confirmed_added_memory_bytes=t.get('confirmed_added_capacity',{}).get('memory_bytes'),
                       source_sha256=hashlib.sha256(source.read_bytes()).hexdigest())
            for key in STAGES:row[key]=t.get('stages',{}).get(key)
            for key in EXTRA:row[key]=t.get(key)
            if data['status']=='successful_repair' and (t.get('schema_version')!=1 or any(row[k] is None for k in STAGES+EXTRA)):
                raise ValueError('Successful repair has incomplete timing records')
            for key in STAGES+EXTRA:
                value=row.get(key)
                if value is not None and (not isinstance(value,(int,float)) or not math.isfinite(value) or value<0):
                    raise ValueError('Invalid timing: '+key)
        rows.append(row)
    summaries=[]
    for key in STAGES+EXTRA:
        values=[r[key] for r in rows if r.get(key) is not None]
        summaries.append({'metric':key,'observed_n':len(values),'missing_n':len(rows)-len(values),
                          'mean':statistics.mean(values) if values else None,'median':statistics.median(values) if values else None,
                          'min':min(values) if values else None,'max':max(values) if values else None,
                          'sample_stddev':statistics.stdev(values) if len(values)>1 else None})
    outcomes={status:sum(r['status']==status for r in rows) for status in sorted({r['status'] for r in rows})}
    report={'campaign':campaign.name,'case':manifest['case'],'planned_runs':manifest['planned_repetitions'],
            'attempted_runs':len(rows),'unattempted_runs':manifest['planned_repetitions']-len(rows),
            'outcomes':outcomes,'cleanup_verified':sum(r['cleanup']=='verified' for r in rows),
            'refusals':sum(r['status']=='refused' for r in rows),'rows':rows,'summary':summaries,
            'limitations':['Consecutive runs on one local KWOK cluster; no generalizable latency percentile or confidence interval claimed',
                           'Assignment times are polling observations, not exact binding timestamps or application readiness',
                           'All durations are seconds; stage totals exclude setup and cleanup',
                           'Missing outcomes remain null and retain their missing count; they are never zero-duration repairs']}
    output.mkdir(parents=True,exist_ok=False)
    (output/'timing_report.json').write_text(json.dumps(report,indent=2)+'\n')
    for name,items in [('runs.csv',rows),('summary.csv',summaries)]:
        fields=list(dict.fromkeys(k for row in items for k in row))
        with (output/name).open('x',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(items)
    print('Saved:',output)
    for r in summaries:
        if r['metric'] in ('workflow_wall_s','diagnosis_s','first_action_to_assignment_observed_s','cleanup_s'):
            print(r)
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--campaign',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();summarize(a.campaign,a.output)
