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
EXTRA=('workflow_wall_s','other_workflow_s','workflow_start_to_detection_s','submission_to_detection_s',
       'detection_to_first_action_s','submission_to_assignment_observed_s','detection_to_assignment_observed_s',
       'first_action_to_assignment_observed_s','last_action_return_to_assignment_observed_s',
       'setup_s','cleanup_s','experiment_wall_s')


def percentile(values, fraction):
    """Linearly interpolated sample percentile; null when no value is observed."""
    if not values:
        return None
    ordered=sorted(values)
    position=(len(ordered)-1)*fraction
    lower=int(position);upper=min(lower+1,len(ordered)-1)
    return ordered[lower]+(ordered[upper]-ordered[lower])*(position-lower)


def write_timing_svg(path, title, rows, label_key, value_key, color):
    """Write a dependency-free SVG bar chart from the summarized records."""
    from html import escape
    valid=[(str(row.get(label_key,'')),row.get(value_key)) for row in rows
           if isinstance(row.get(value_key),(int,float)) and row[value_key]>=0]
    width=960;left=250;right=105;top=72;bar_h=24;gap=22
    height=max(150,top+len(valid)*(bar_h+gap)+42);maximum=max((v for _,v in valid),default=1) or 1
    parts=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
           '<rect width="100%" height="100%" fill="#ffffff"/>',
           f'<text x="24" y="38" font-family="Arial,sans-serif" font-size="21" font-weight="700" fill="#111827">{escape(title)}</text>']
    for index,(label,value) in enumerate(valid):
        y=top+index*(bar_h+gap);bar_width=(width-left-right)*value/maximum
        parts.append(f'<text x="{left-12}" y="{y+18}" text-anchor="end" font-family="Arial,sans-serif" font-size="13" fill="#374151">{escape(label)}</text>')
        parts.append(f'<rect x="{left}" y="{y}" width="{bar_width:.2f}" height="{bar_h}" rx="6" fill="{color}"/>')
        parts.append(f'<text x="{left+bar_width+8:.2f}" y="{y+18}" font-family="Arial,sans-serif" font-size="12" fill="#111827">{value:.3f} s</text>')
    parts.append('</svg>')
    path.write_text('\n'.join(parts)+'\n')


def summarize(campaign, output):
    manifest=json.loads((campaign/'campaign.json').read_text())
    if manifest['status'] not in ('completed','stopped_on_failure'):raise ValueError('Campaign is incomplete')
    repetitions=[r['repetition'] for r in manifest['runs']]
    if repetitions!=list(range(1,len(repetitions)+1)):raise ValueError('Missing or duplicate repetition IDs')
    if manifest['status']=='completed' and len(repetitions)!=manifest['planned_repetitions']:raise ValueError('Incomplete completed campaign')
    rows=[]
    for record in manifest['runs']:
        row={'repetition':record['repetition'],'case':manifest['case'],'result_available':False,
             'status':'launcher_failure','cleanup':'unknown','returncode':record.get('returncode')}
        if record.get('result'):
            source=(campaign/record['result']).resolve()
            if not source.is_relative_to(campaign.resolve()):raise ValueError('Result path escapes campaign')
            data=json.loads(source.read_text());t=data.get('timings',{})
            row.update(run_id=source.parent.name,result_available=True,status=data['status'],cleanup=data['cleanup'],
                       action_count=data.get('action_count'),confirmed_added_nodes=t.get('confirmed_added_capacity',{}).get('nodes'),
                       confirmed_added_cpu_m=t.get('confirmed_added_capacity',{}).get('cpu_m'),
                       confirmed_added_memory_bytes=t.get('confirmed_added_capacity',{}).get('memory_bytes'),
                       assignment_observed=t.get('assignment_observed'),
                       application_ready_s=t.get('application_ready_s'),
                       application_completion_s=t.get('application_completion_s'),
                       source_sha256=hashlib.sha256(source.read_bytes()).hexdigest())
            for key in STAGES:row[key]=t.get('stages',{}).get(key)
            for key in EXTRA:row[key]=t.get(key)
            if data['status']=='successful_repair' and (t.get('schema_version')!=1 or any(row[k] is None for k in STAGES+EXTRA)):
                raise ValueError('Successful repair has incomplete timing records')
            for key in STAGES+EXTRA:
                value=row.get(key)
                if value is not None and (not isinstance(value,(int,float)) or not math.isfinite(value) or value<0):
                    raise ValueError('Invalid timing: '+key)
            if row['status']=='successful_repair' and row.get('assignment_observed') is not True:
                raise ValueError('Successful repair lacks an observed assignment')
        rows.append(row)
    summaries=[]
    for key in STAGES+EXTRA:
        values=[r[key] for r in rows if r.get(key) is not None]
        summaries.append({'metric':key,'observed_n':len(values),'missing_n':len(rows)-len(values),
                          'mean':statistics.mean(values) if values else None,'median':statistics.median(values) if values else None,
                          'min':min(values) if values else None,'max':max(values) if values else None,
                          'p25':percentile(values,0.25),'p75':percentile(values,0.75),'p90':percentile(values,0.90),
                          'sample_stddev':statistics.stdev(values) if len(values)>1 else None})
    outcomes={status:sum(r['status']==status for r in rows) for status in sorted({r['status'] for r in rows})}
    cleanup_outcomes={status:sum(r['cleanup']==status for r in rows) for status in sorted({r['cleanup'] for r in rows})}
    refusal_count=outcomes.get('refused',0)
    report={'campaign':campaign.name,'case':manifest['case'],'planned_runs':manifest['planned_repetitions'],
            'attempted_runs':len(rows),'unattempted_runs':manifest['planned_repetitions']-len(rows),
            'outcomes':outcomes,'cleanup_outcomes':cleanup_outcomes,
            'assignment_observed':sum(r.get('assignment_observed') is True for r in rows),
            'cleanup_verified':cleanup_outcomes.get('verified',0),
            'refusals':refusal_count,'refusal_rate':refusal_count/len(rows) if rows else None,
            'rows':rows,'summary':summaries,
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
    stage_summary=[{'stage':r['metric'],'median_s':r['median']} for r in summaries
                   if r['metric'] in ('submission_to_detection_s','diagnosis_s','planning_exclusive_s',
                                      'validation_compute_s','action_s','detection_to_assignment_observed_s')]
    write_timing_svg(output/'stage_medians.svg','Median recovery timing by stage',stage_summary,
                     'stage','median_s','#1759d9')
    write_timing_svg(output/'cleanup_per_run.svg','Cleanup time by run',rows,'run_id','cleanup_s','#16a085')
    print('Saved:',output)
    for r in summaries:
        if r['metric'] in ('workflow_wall_s','diagnosis_s','first_action_to_assignment_observed_s','cleanup_s'):
            print(r)
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--campaign',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();summarize(a.campaign,a.output)
