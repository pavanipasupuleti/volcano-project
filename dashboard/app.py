"""The Volcano Streamlit application."""
from html import escape
import json
from pathlib import Path
import sys
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

sys.path.insert(0, str(Path(__file__).resolve().parent))
import services as api

st.set_page_config(page_title='Volcano', page_icon='🌋', layout='wide', initial_sidebar_state='expanded')


def human(value):
    return str(value).replace('_', ' ').capitalize()


def sec(value):
    return f'{value:.3f} s' if isinstance(value, (float, int)) else '—'


def metrics(items):
    for col, (label, value) in zip(st.columns(len(items)), items):
        col.metric(label, value)


@st.cache_data(ttl=10, show_spinner=False)
def observe(selected_context):
    try:
        return api.cluster_snapshot(), None
    except Exception as error:
        return None, f'{type(error).__name__}: {error}'


with st.sidebar:
    st.title('Volcano')
    page = st.radio('Navigation', ['Dashboard', 'Jobs', 'Recovery', 'Cluster', 'Experiments', 'Performance', 'Datasets'], label_visibility='collapsed')

p = {'bg':'#ffffff','panel':'#ffffff','text':'#111827','muted':'#4b5563','border':'#d1d5db'}
st.markdown(f'''<style>
[data-testid="stAppViewContainer"], [data-testid="stHeader"] {{background:{p['bg']};color:{p['text']};}}
[data-testid="stSidebar"] {{background:#111827;color:#f9fafb;}}
[data-testid="stSidebar"] * {{color:#f9fafb;}}
[data-testid="stSidebar"] [data-testid="stRadioOption"] {{padding:12px 16px;border-radius:8px;width:100%;}}
[data-testid="stSidebar"] [data-testid="stRadioOption"][data-selected="true"] {{background:#1759d9;}}
[data-testid="stSidebar"] [data-testid="stRadioOption"] > div > div:first-child {{display:none;}}
[data-testid="stSidebar"] [data-testid="stRadioOption"] p {{font-size:16px;}}
[data-testid="stSidebar"] [data-testid="stRadioOption"]:focus-within {{outline:2px solid #7caeff;}}
[data-testid="stMainBlockContainer"] {{padding-top:2rem;max-width:1600px;}}
[data-testid="stMetric"] {{background:{p['panel']};border:1px solid {p['border']};border-radius:10px;padding:16px;}}
[data-testid="stMetricValue"] {{font-size:1.9rem;color:{p['text']};}}
[data-testid="stMetricLabel"] p {{white-space:normal;overflow:visible;}}
h1,h2,h3,p,label,[data-testid="stCaptionContainer"] {{color:{p['text']};}}
[data-testid="stCaptionContainer"] {{opacity:.8;}}
[data-testid="stDeployButton"] {{display:none;}}
.node {{padding:16px;border:1px solid {p['border']};border-left:4px solid #2b72e9;border-radius:8px;background:{p['panel']};margin:10px 0;}}
.node b {{display:block;margin-bottom:8px;overflow-wrap:anywhere;}}
.node span {{font-size:14px;color:{p['muted']};}}
button[kind="primary"] {{background:#1759d9;border-color:#1759d9;}}
button[kind="primary"] p {{color:#ffffff;}}
button[kind="secondary"] {{background:{p['panel']};border-color:{p['border']};}}
@media(max-width:1000px) {{[data-testid="stHorizontalBlock"] {{flex-wrap:wrap;}} [data-testid="stColumn"] {{min-width:180px;}}}}
</style>''', unsafe_allow_html=True)
left, right = st.columns([8, 1], gap='small')
with left:
    st.title(page)
    st.markdown('Kubernetes cluster')
with right:
    st.markdown('<div style="height:30px"></div>', unsafe_allow_html=True)
    if st.button('↻ Refresh', width='stretch', key='global-refresh'):
        observe.clear()
        st.rerun()


def animated_bars(title, rows, *, label_key, value_key, color='#1759d9', unit='s'):
    """A compact, data-backed SVG-like CSS chart with a short entrance motion."""
    values = [row.get(value_key) for row in rows]
    values = [v for v in values if isinstance(v, (int, float)) and v >= 0]
    if not values:
        st.info(f'{title}: no timing values recorded.')
        return
    maximum = max(values) or 1
    body = []
    for index, row in enumerate(rows):
        value = row.get(value_key)
        if not isinstance(value, (int, float)) or value < 0:
            continue
        width = min(100, value / maximum * 100)
        label = escape(str(row.get(label_key, '—')))
        body.append(
            f'<div class="bar-row"><div class="bar-label" title="{label}">{label}</div>'
            f'<div class="bar-track"><div class="bar-fill" style="--w:{width:.3f}%;--i:{index};background:{color}"></div></div>'
            f'<div class="bar-value">{value:.3f} {unit}</div></div>'
        )
    html = f'''<section class="chart-card"><div class="chart-title">{escape(title)}</div>
    {''.join(body)}<style>
    *{{box-sizing:border-box}}body{{margin:0;font-family:system-ui,-apple-system,sans-serif;color:#111827}}
    .chart-card{{padding:18px;border:1px solid #d1d5db;border-radius:12px;background:#fff;min-height:190px}}
    .chart-title{{font-size:16px;font-weight:650;margin:0 0 17px}}
    .bar-row{{display:grid;grid-template-columns:minmax(90px,145px) 1fr 76px;gap:10px;align-items:center;margin:12px 0}}
    .bar-label{{font-size:12px;color:#4b5563;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
    .bar-track{{height:13px;border-radius:8px;background:#edf1f7;overflow:hidden}}
    .bar-fill{{height:100%;width:var(--w);border-radius:8px;transform-origin:left;animation:grow .85s cubic-bezier(.2,.75,.25,1) both;animation-delay:calc(var(--i)*70ms)}}
    .bar-value{{font-size:12px;text-align:right;font-variant-numeric:tabular-nums;color:#111827}}
    @keyframes grow{{from{{transform:scaleX(0)}}to{{transform:scaleX(1)}}}}
    @media(prefers-reduced-motion:reduce){{.bar-fill{{animation:none}}}}
    </style></section>'''
    components.html(html, height=max(205, 72 + len(body) * 38), scrolling=False)


def live():
    with st.spinner('Reading cluster…'):
        snapshot, error = observe(api.context())
    if error:
        st.error(f"Kubernetes API for `{api.context()}` is unreachable. Live values are hidden.")
        if 'connection refused' in error.lower() or 'operation not permitted' in error.lower():
            st.write('The saved context points to an API endpoint that is not accepting connections. Docker Desktop or the kind control-plane may be stopped, or the context may contain an old API address.')
        else:
            st.write('Check Docker Desktop and the selected Kubernetes context, then press Refresh. Saved experiment and recovery records remain available while the cluster is offline.')
        st.caption('Start Docker Desktop and the local kind cluster, then refresh.')
        if api.journal_paths():
            st.warning('A recovery safety journal is unresolved. Do not start another recovery run. Verify cluster state and journal resources after the API is reachable.')
        return None
    return snapshot


def node_rows(snapshot):
    from resource_accounting import node_capacity
    try:
        accounting = node_capacity(snapshot)
        accounting_error = None
    except (ValueError, KeyError, TypeError) as error:
        accounting = {}
        accounting_error = str(error)
    rows = []
    for node in snapshot['nodes']['items']:
        name = node['metadata']['name']
        capacity = accounting.get(name, {})
        alloc = capacity.get('allocatable', {})
        requested = capacity.get('requested', {})
        available = capacity.get('available', {})
        rows.append({'Node':name,
                     'Ready':any(c['type']=='Ready' and c['status']=='True' for c in node.get('status',{}).get('conditions',[])),
                     'Kind':'KWOK' if node['metadata'].get('annotations',{}).get('kwok.x-k8s.io/node')=='fake' else 'kind',
                     'CPU allocatable (cores)':alloc.get('cpu_m',0)/1000 if alloc else 'Unknown',
                     'CPU requested (cores)':requested.get('cpu_m',0)/1000 if alloc else 'Unknown',
                     'CPU available (cores)':available.get('cpu_m',0)/1000 if alloc else 'Unknown',
                     'Memory allocatable':node.get('status',{}).get('allocatable',{}).get('memory','Unknown'),
                     'Taints':', '.join(t['key'] for t in node.get('spec',{}).get('taints',[])) or 'None'})
    if accounting_error:
        st.warning('Resource request accounting is unknown for this snapshot: ' + accounting_error)
    return rows


def pod_phase_rows(pods):
    """Separate cluster infrastructure pods from application/experiment pods."""
    rows = []
    for pod in pods:
        namespace = pod.get('metadata', {}).get('namespace', 'default')
        kind = 'Infrastructure' if namespace in ('kube-system', 'volcano-system', 'local-path-storage') else 'Workload / experiment'
        rows.append({'Group': kind, 'Phase': pod.get('status', {}).get('phase', 'Unknown')})
    return pd.DataFrame(rows)


def cpu_capacity_frame(nodes):
    rows=[]
    for node in nodes:
        if isinstance(node['CPU allocatable (cores)'], (int,float)):
            requested=node['CPU requested (cores)']
            available=node['CPU available (cores)']
            rows.append({'Node':node['Node'],'Requested':max(0,requested),
                         'Available':max(0,available),'Over-requested':max(0,-available)})
    return pd.DataFrame(rows).set_index('Node') if rows else pd.DataFrame()


def recovery_failure_explanation(result, folder):
    reason = str(result.get('reason', ''))
    if 'patch node' in reason and '/metadata/labels' in reason:
        observations = sorted((Path(folder) / 'patch-observations').glob('*.json'))
        for path in reversed(observations):
            try:
                evidence = api.read_json(path)
                before = evidence.get('before', {}).get('metadata', {}).get('labels', {})
                after = evidence.get('after_failure', {}).get('metadata', {}).get('labels', {})
                added = sorted(set(after) - set(before))
            except (OSError, ValueError, TypeError):
                continue
            if added:
                return (f"Repair stopped while activating the simulated node: KWOK added the controller label "
                        f"`{added[0]}` after the node was inspected. The old safety check compared the entire label map, "
                        "so it refused the uncordon patch. The pod was not assigned.")
        return ('Repair stopped while activating the simulated node because its labels changed between inspection '
                'and the guarded uncordon patch. The pod was not assigned.')
    lowered = reason.lower()
    if 'connection refused' in lowered or 'operation not permitted' in lowered:
        return 'The Kubernetes API connection was lost during this run. Cleanup evidence was retained.'
    if 'patch node' in lowered or 'request is invalid' in lowered:
        return 'A guarded node repair was refused because the node changed during the operation. The workload was not assigned.'
    if reason:
        return 'The recovery action failed. The workload was not confirmed as scheduled; inspect the saved run evidence if needed.'
    return ''


def show_run(run):
    st.caption('Recorded run · ' + run['id'])
    metrics([('Outcome',human(run['status'])),('Actions',run.get('action_count','—')),
             ('Workflow',sec(run.get('elapsed_seconds'))),('Cleanup',human(run.get('cleanup','unknown')))])
    if run.get('cleanup_reason') and run.get('cleanup') != 'verified':
        st.warning('Cleanup needs attention: ' + human(run['cleanup']))
    frames=api.recovery_frames(run['folder'])
    if not frames:
        st.info('No workflow observations were saved for this run.')
        return
    position=st.select_slider('Observation',options=list(range(len(frames))),
                              format_func=lambda i:f"{i+1} · {frames[i]['evidence']['collection_finished_at']}",
                              key='frame-'+run['id']) if len(frames)>1 else 0
    frame=frames[position]; evidence=frame['evidence']; job=evidence['job']
    plan=frame.get('plan') or {}; diagnosis=plan.get('diagnosis') or {}
    key=api.policy()['experiment_label_key']
    pool={t['template']['spec'].get('nodeSelector',{}).get(key) for t in job['spec']['tasks']}
    nodes=[n for n in evidence['nodes']['items'] if n['metadata'].get('labels',{}).get(key) in pool and n['metadata'].get('labels',{}).get(key)]
    names={n['metadata']['name'] for n in nodes}
    pods=[x for x in evidence['pods']['items'] if any(o.get('uid')==job['metadata']['uid'] for o in x['metadata'].get('ownerReferences',[]))]
    a,b=st.columns([1,1.4])
    with a,st.container(border=True):
        st.subheader(job['metadata']['name']); st.caption(job['metadata']['namespace'])
        st.write('**State:**',human(diagnosis.get('lifecycle',{}).get('state','unknown')))
        requests=[{'Task':t['name'],'Replicas':t['replicas'],'Requests':json.dumps(c.get('resources',{}).get('requests',{}))}
                  for t in job['spec']['tasks'] for c in t['template']['spec']['containers']]
        st.dataframe(pd.DataFrame(requests),hide_index=True,width='stretch')
        for cause in sorted({x['cause'] for x in diagnosis.get('blockers',[]) if x.get('node') in names}):
            st.warning(human(cause))
        if pods:
            st.write('**Assignment:**',', '.join(x['spec'].get('nodeName') or 'Pending' for x in pods))
    with b,st.container(border=True):
        st.subheader('Placement topology')
        for node in nodes:
            name=node['metadata']['name']; alloc=node.get('status',{}).get('allocatable',{})
            taints=', '.join(t['key'] for t in node.get('spec',{}).get('taints',[])) or 'None'
            bound=sum(x['spec'].get('nodeName')==name for x in pods)
            st.markdown(f'<div class="node"><b>{escape(name)}</b><span>CPU {escape(str(alloc.get("cpu","—")))} · Memory {escape(str(alloc.get("memory","—")))} · Assigned workload pods {bound}<br>Taints: {escape(taints)}</span></div>',unsafe_allow_html=True)
        st.write('**Plan:**',human(plan.get('status','unknown')))
    st.subheader('Action history')
    attempts=run.get('timings',{}).get('action_attempts',[])
    if attempts:
        st.dataframe(pd.DataFrame([{'Action':human(a['action']),'Outcome':human(a['outcome']),'Seconds':a['duration_s']} for a in attempts]),hide_index=True,width='stretch')
    else:
        intents=[{'Observation':f['sequence'],'Recorded intent':human(f['intent']['action'])} for f in frames if f.get('intent')]
        if intents:
            st.dataframe(pd.DataFrame(intents),hide_index=True,width='stretch'); st.caption('Intent records alone do not confirm API execution.')
        else:
            st.info('No repair action was recorded.')


if page=='Dashboard':
    @st.fragment(run_every=10)
    def dashboard_live():
        snapshot=live()
        if snapshot:
            nodes=node_rows(snapshot); pods=snapshot['pods']['items']
            workload=[p for p in pods if p.get('metadata',{}).get('namespace') not in ('kube-system','volcano-system','local-path-storage')]
            jobs=snapshot['jobs']['items']
            volcano_pods=[p for p in pods if p.get('metadata',{}).get('namespace')=='volcano-system']
            volcano_ready=sum(all(c.get('ready') for c in p.get('status',{}).get('containerStatuses',[]))
                              and bool(p.get('status',{}).get('containerStatuses')) for p in volcano_pods)
            metrics([('Cluster nodes',len(nodes)),('Ready',sum(n['Ready'] for n in nodes)),
                     ('Volcano components ready',f'{volcano_ready}/{len(volcano_pods)}'),
                     ('Volcano jobs',len(jobs)),('Pending workload pods',sum(p.get('status',{}).get('phase')=='Pending' for p in workload))])
            left,right=st.columns([1.15,1])
            with left,st.container(border=True):
                st.subheader('CPU capacity by node')
                capacity=cpu_capacity_frame(nodes)
                if not capacity.empty:
                    st.bar_chart(capacity[['Requested','Available','Over-requested']],stack=False,height=300,
                                 color=['#111827','#2563eb','#dc2626'])
                else:
                    st.info('Capacity accounting is unavailable for this snapshot.')
                st.caption('CPU requested by active pods and remaining allocatable CPU. This is scheduler capacity, not measured CPU usage.')
            with right,st.container(border=True):
                st.subheader('Pod state by group')
                chart=pod_phase_rows(pods)
                if not chart.empty:
                    chart=chart.groupby(['Group','Phase']).size().unstack(fill_value=0)
                    phase_colors={'Pending':'#dc2626','Running':'#2563eb','Succeeded':'#16a34a','Failed':'#111827','Unknown':'#6b7280'}
                    st.bar_chart(chart,height=300,color=[phase_colors.get(phase,'#6b7280') for phase in chart.columns])
                else:
                    st.info('No pods observed.')
            st.caption('Infrastructure pods are shown separately from workload pods.')
            st.caption('Data source: Kubernetes API. This cluster does not currently expose Prometheus CPU usage metrics; the charts show declared requests and scheduler capacity, not live CPU utilization.')
        st.subheader('Recent recovery runs')
        runs=api.recovery_runs()
        if runs:
            st.dataframe(pd.DataFrame([{'Run':r['id'],'Scenario':api.CASES.get(r.get('case'),human(r.get('case','unknown'))),'Outcome':human(r['status']),
                                       'Actions':r.get('action_count'),'Cleanup':human(r.get('cleanup','unknown'))} for r in runs[:8]]),hide_index=True,width='stretch')
        else:
            st.info('No recovery runs are recorded yet.')
    dashboard_live()

elif page=='Jobs':
    st.caption('Inspect active Volcano Jobs and collect scheduling evidence for diagnosis.')
    @st.fragment(run_every=10)
    def jobs_live():
        snapshot=live()
        if snapshot:
            rows=[{'Job':j['metadata']['name'],'Namespace':j['metadata'].get('namespace'),'Phase':j.get('status',{}).get('state',{}).get('phase','Unknown'),
                   'Minimum group':j.get('spec',{}).get('minAvailable'),'Scheduler':j.get('spec',{}).get('schedulerName','default')} for j in snapshot['jobs']['items']]
            if not rows:
                st.info('No active Volcano Jobs. Recovery test jobs are temporary and cleaned up after each run.')
            else:
                namespace=st.selectbox('Namespace',['All']+sorted({r['Namespace'] for r in rows}))
                filtered=[r for r in rows if namespace=='All' or r['Namespace']==namespace]
                st.dataframe(pd.DataFrame(filtered),hide_index=True,width='stretch')
                selected=st.selectbox('Job to diagnose',range(len(filtered)),format_func=lambda i:filtered[i]['Namespace']+'/'+filtered[i]['Job'])
                if st.button('Collect evidence and diagnose',type='primary'):
                    try:
                        with st.spinner('Collecting fresh scheduling evidence…'):
                            d=api.diagnose_live(filtered[selected]['Namespace'],filtered[selected]['Job'])
                        st.write('**Diagnosis:**',human(d['status']))
                        if d['blockers']:
                            st.dataframe(pd.DataFrame(d['blockers']),hide_index=True,width='stretch')
                        else:
                            st.info(d.get('scheduling_action',{}).get('reason','No supported blocker found'))
                        st.caption('This diagnosis is based on a live API snapshot. It does not execute recovery.')
                    except Exception:
                        st.error('Could not collect fresh evidence. Check cluster connectivity and refresh.')
    jobs_live()

elif page=='Cluster':
    st.caption('Live inventory from Kubernetes. CPU shows requested and allocatable capacity, not CPU utilization.')
    @st.fragment(run_every=10)
    def cluster_live():
        snapshot=live()
        if snapshot:
            nodes=node_rows(snapshot)
            st.subheader('Nodes and capacity')
            st.dataframe(pd.DataFrame(nodes),hide_index=True,width='stretch')
            a,b=st.columns(2)
            a.metric('Kubernetes nodes',len(nodes))
            b.metric('Volcano scheduler jobs',len(snapshot['jobs']['items']))
            st.subheader('Pods')
            all_pods=snapshot['pods']['items']
            namespaces=sorted({x['metadata'].get('namespace','default') for x in all_pods})
            namespace=st.selectbox('Filter namespace',['All']+namespaces)
            rows=[{'Pod':x['metadata']['name'],'Namespace':x['metadata'].get('namespace'),'Phase':x.get('status',{}).get('phase','Unknown'),
                   'Ready containers':sum(1 for c in x.get('status',{}).get('containerStatuses',[]) if c.get('ready')),
                   'Containers':len(x.get('status',{}).get('containerStatuses',[])),
                   'Node':x.get('spec',{}).get('nodeName') or 'Not assigned',
                   'Waiting reason':', '.join(c.get('state',{}).get('waiting',{}).get('reason','') for c in x.get('status',{}).get('containerStatuses',[]) if c.get('state',{}).get('waiting')) or '—'}
                   for x in all_pods if namespace=='All' or x['metadata'].get('namespace')==namespace]
            st.dataframe(pd.DataFrame(rows),hide_index=True,width='stretch')
            st.subheader('How this cluster is assembled')
            st.markdown('1. **kind** provides the local Kubernetes cluster.\n2. **Volcano** supplies the batch scheduler and Volcano Job API.\n3. **KWOK** provides simulated worker nodes for repeatable scheduling experiments.\n4. The dashboard reads cluster objects; it does not create or install the cluster.')
    cluster_live()

elif page=='Recovery':
    mode=st.segmented_control('Recovery mode',['Run recovery','Run history'],default='Run recovery')
    if mode=='Run recovery':
        st.caption('Runs a short-lived, isolated recovery test on the local cluster.')
        case=st.selectbox('Scenario',list(api.CASES),format_func=api.CASES.get)
        if st.button('Start recovery',type='primary'):
            try:
                folder=api.start_recovery(case); st.success('Started '+folder.name)
            except Exception:
                st.error('Could not start recovery. Check cluster connectivity and unresolved safety journals.')

        @st.fragment(run_every=3)
        def progress():
            processes=api.dashboard_jobs()
            if not processes:
                st.info('No dashboard recovery process has been started.'); return
            selected=st.selectbox('Execution',range(len(processes)),format_func=lambda i:processes[i]['id'])
            process=processes[selected]
            folders=list((process['folder']/'runs').glob('connected-smoke-*'))
            if folders:
                try:
                    result=folders[0]/'result.json'
                    if result.exists():
                        r=api.read_json(result)
                        record=next((x for x in api.recovery_runs() if x['id']==folders[0].name),{})
                        cleanup=record.get('cleanup',r.get('cleanup','unknown'))
                        metrics([('Outcome',human(r['status'])),('Cleanup',human(cleanup)),('Actions',r.get('action_count','—'))])
                        explanation=recovery_failure_explanation(r,folders[0])
                        if explanation:
                            st.error(explanation) if r['status'] in ('execution_failure','cleanup_failure') else st.caption(explanation)
                        if api.journal_paths():
                            st.warning('A safety journal is unresolved. Do not start another recovery until its resources are independently checked and the journal is resolved.')
                    elif process['status']=='running':
                        st.info('Recovery is running. Results will appear here when it finishes.')
                    elif process['status'] != 'running':
                        st.error('Recovery ended before a result was saved. Check the safety journal before starting another run.')
                except json.JSONDecodeError:
                    st.info('Updating evidence…')
        progress()
    else:
        runs=api.recovery_runs()
        if runs:
            idx=st.selectbox('Run',range(len(runs)),format_func=lambda i:f"{runs[i]['id']} · {human(runs[i]['status'])}")
            show_run(runs[idx])
        else:
            st.info('No recorded recovery runs available.')

elif page=='Experiments':
    study=st.selectbox('Experiment',['Diagnosis benchmark','Repair policy comparison'])
    m,_=api.experiments()
    labels={'message_baseline':'Message-only baseline','structural':'Structural diagnosis','without_reservations':'Without resource reservations','without_selectors_taints':'Without selector and taint checks'}
    if study=='Diagnosis benchmark':
        st.caption('Held-out synthetic v5 cases. All methods use the same inputs; a case is correct only when every diagnosed cause matches the answer. These are not production accuracy claims.')
        rows=[{'Method':labels.get(k,human(k)),'Exact matches':v['total']['exact_correct'],'Scored cases':v['total']['runs'],
               'Exact-set accuracy (%)':round(100*v['total']['exact_accuracy'],1),
               'Cause precision (%)':round(100*v['multilabel']['micro']['precision'],1),
               'Cause recall (%)':round(100*v['multilabel']['micro']['recall'],1),
               'Cause F1 (%)':round(100*v['multilabel']['micro']['f1'],1)} for k,v in m['diagnosis'].items()]
        df=pd.DataFrame(rows)
        st.subheader('Exact-set accuracy by method')
        chart_labels={'Message-only baseline':'Message baseline','Structural diagnosis':'Structural diagnosis',
                      'Without resource reservations':'No reservations','Without selector and taint checks':'No selector / taint'}
        chart_df=df.assign(Method=df['Method'].map(chart_labels).fillna(df['Method']))
        st.bar_chart(chart_df.set_index('Method')['Exact-set accuracy (%)'],color='#1759d9',horizontal=True)
        st.dataframe(df,hide_index=True,width='stretch')
        st.caption('Message baseline uses scheduler text; structural diagnosis checks cluster evidence. The two “No …” rows show which checks were removed.')
    elif study=='Repair policy comparison':
        st.caption('Snapshot v3 · modeled placement outcomes')
        labels={'no_action':'Untreated workloads','fixed_one_node':'Single-node policy','evidence_driven':'Constraint-aware policy'}
        df=pd.DataFrame([{'Policy':labels[r['method']],'Feasible':r['modeled_feasible'],'Infeasible':r['modeled_infeasible'],'Refused':r['refused'],'Cases':r['blocked_cases']} for r in m['recovery_comparison']])
        st.bar_chart(df.set_index('Policy')[['Feasible','Infeasible','Refused']],horizontal=True); st.dataframe(df,hide_index=True,width='stretch')

elif page=='Performance':
    st.caption('Recorded recovery timings and cluster tool versions.')
    try:
        _, timing_rows, env = api.performance_data()
    except (OSError, ValueError, KeyError) as error:
        st.error(f'Could not load saved performance evidence: {error}')
        timing_rows, env = [], {}

    successful = [r for r in timing_rows if r.get('status') == 'successful_repair']
    cleanup_ok = sum(r.get('cleanup') == 'verified' for r in timing_rows)
    assigned = sum(r.get('assignment_observed') is True for r in timing_rows)
    refused = sum(r.get('status') == 'refused' for r in timing_rows)
    metrics([
        ('Timed runs', str(len(timing_rows))),
        ('Successful repairs', f'{len(successful)} / {len(timing_rows)}'),
        ('Assignment observed', f'{assigned} / {len(timing_rows)}'),
        ('Refusal rate · timed runs', f'{refused} / {len(timing_rows)} ({100 * refused / len(timing_rows):.1f}%)' if timing_rows else '—'),
        ('Cleanup verified', f'{cleanup_ok} / {len(timing_rows)}'),
    ])

    if timing_rows:
        stage_labels = {
            'Detection': 'submission_to_detection_s',
            'Diagnosis': 'diagnosis_s', 'Planning': 'planning_exclusive_s',
            'Validation': 'validation_compute_s', 'Repair action': 'action_s',
            'Detection → assignment': 'detection_to_assignment_observed_s',
        }
        stage_rows = []
        for label, field in stage_labels.items():
            values = [r.get(field) for r in timing_rows if isinstance(r.get(field), (int, float))]
            if values:
                stage_rows.append({'Stage': label, 'Median': float(pd.Series(values).median())})
        by_stage, by_run = st.columns([1, 1])
        with by_stage:
            animated_bars('Typical time by stage · median seconds', stage_rows,
                          label_key='Stage', value_key='Median', color='#1759d9')
        with by_run:
            measure_options = {
                'Submission → assignment observed': 'submission_to_assignment_observed_s',
                'Detection → assignment observed': 'detection_to_assignment_observed_s',
                'Diagnosis to verified assignment': 'workflow_wall_s',
                'Cleanup': 'cleanup_s', 'Full experiment': 'experiment_wall_s',
            }
            selected_measure = st.selectbox('Compare runs by', list(measure_options), key='performance-measure')
            run_rows = [{'Run': r.get('run_id'), 'Seconds': r.get(measure_options[selected_measure])} for r in timing_rows]
            animated_bars(selected_measure + ' · seconds', run_rows,
                          label_key='Run', value_key='Seconds', color='#16a085')

        st.subheader('Timing spread')
        timing_fields = [
            ('Detection', 'submission_to_detection_s'), ('Diagnosis', 'diagnosis_s'),
            ('Planning', 'planning_exclusive_s'), ('Validation', 'validation_compute_s'),
            ('Repair action', 'action_s'), ('Workflow total', 'workflow_wall_s'),
            ('Other workflow time', 'other_workflow_s'),
            ('Submission → detection', 'submission_to_detection_s'),
            ('Submission → assignment observed', 'submission_to_assignment_observed_s'),
            ('Detection → assignment observed', 'detection_to_assignment_observed_s'),
            ('Detection → first action', 'detection_to_first_action_s'),
            ('First action → assignment observed', 'first_action_to_assignment_observed_s'),
            ('Last action return → assignment observed', 'last_action_return_to_assignment_observed_s'),
            ('Initial observation', 'observation_s'),
            ('Validation evidence observation', 'validation_observation_s'),
            ('Setup', 'setup_s'), ('Cleanup', 'cleanup_s'), ('Full experiment', 'experiment_wall_s'),
        ]
        spread = []
        for label, field in timing_fields:
            values = [float(r[field]) for r in timing_rows if isinstance(r.get(field), (int, float))]
            spread.append({
                'Measurement': label, 'Runs': len(values),
                'Median (s)': round(float(pd.Series(values).median()), 4) if values else '—',
                'P25 (s)': round(float(pd.Series(values).quantile(0.25)), 4) if values else '—',
                'P75 (s)': round(float(pd.Series(values).quantile(0.75)), 4) if values else '—',
                'P90 (s)': round(float(pd.Series(values).quantile(0.90)), 4) if values else '—',
                'Minimum (s)': round(min(values), 4) if values else '—',
                'Maximum (s)': round(max(values), 4) if values else '—',
                'Std. dev. (s)': round(float(pd.Series(values).std()), 4) if len(values) > 1 else '—',
            })
        st.dataframe(pd.DataFrame(spread), hide_index=True, width='stretch')

        st.subheader('Recovery runs')
        run_table = []
        for r in timing_rows:
            run_table.append({
                'Run ID': r.get('run_id', '—'), 'Scenario': human(r.get('case', 'unknown')),
                'Outcome': human(r.get('status', 'unknown')),
                'Actions': r.get('action_count') if r.get('action_count') is not None else '—',
                'Added simulated capacity': (
                    f"{r.get('confirmed_added_nodes') or 0} node(s) · "
                    f"{(r.get('confirmed_added_cpu_m') or 0) / 1000:.1f} CPU"
                    if r.get('confirmed_added_nodes') is not None or r.get('confirmed_added_cpu_m') is not None
                    else '—'
                ),
                'Assignment observed': 'Yes' if r.get('assignment_observed') is True else 'No',
                'Application ready': 'Not measured' if r.get('application_ready_s') is None else sec(r['application_ready_s']),
                'Application complete': 'Not measured' if r.get('application_completion_s') is None else sec(r['application_completion_s']),
                'Cleanup': human(r.get('cleanup', 'unknown')),
                'Diagnosis (s)': sec(r.get('diagnosis_s')),
                'Planning (s)': sec(r.get('planning_exclusive_s')),
                'Action (s)': sec(r.get('action_s')),
                'Assignment observed (s)': sec(r.get('detection_to_assignment_observed_s')),
                'Cleanup (s)': sec(r.get('cleanup_s')),
            })
        st.dataframe(pd.DataFrame(run_table), hide_index=True, width='stretch')
        st.caption('Assignment means Kubernetes reported a node for each owned pod. KWOK does not run the application container, so readiness and completion are not measured.')
    else:
        st.info('No timed recovery runs have been saved yet.')

    st.subheader('Recorded environment')
    commands = env.get('commands', [])
    versions = {'Python': str(env.get('python', 'Not recorded')).split(' ')[0]}
    packages = {x.get('name', '').lower(): x.get('version') for x in env.get('packages', [])}
    for command in commands:
        argv, stdout = command.get('command', []), command.get('stdout', '')
        if argv[:1] == ['kind']:
            pieces = stdout.strip().split()
            versions['kind'] = pieces[1] if len(pieces) > 1 else 'Recorded'
        elif argv[:1] == ['docker']:
            try:
                versions['Docker'] = json.loads(stdout).get('Server', {}).get('Version', 'Recorded')
            except (ValueError, AttributeError):
                versions['Docker'] = 'Recorded'
        elif argv[:1] == ['kubectl']:
            try:
                kubernetes = json.loads(stdout)
                versions['kubectl'] = kubernetes.get('clientVersion', {}).get('gitVersion', 'Recorded')
                versions['Kubernetes API'] = kubernetes.get('serverVersion', {}).get('gitVersion', 'Recorded')
            except (ValueError, AttributeError):
                pass
    for label, package in [('Streamlit', 'streamlit'), ('Pandas', 'pandas'), ('PyYAML', 'pyyaml')]:
        if packages.get(package):
            versions[label] = packages[package]
    for component, label in [('volcano-scheduler', 'Volcano Scheduler'), ('kwok-controller', 'KWOK')]:
        images = env.get(component, {}).get('images', [])
        if images:
            versions[label] = images[0].rsplit(':', 1)[-1]
    toolchain = env.get('supplemental_cluster_toolchain', {})
    release = toolchain.get('volcano_release', {})
    if release:
        versions['Helm client'] = toolchain.get('helm_client', 'Not recorded')
        versions['Volcano Helm chart'] = release.get('chart', 'Not recorded')
    version_rows = [{'Component': name, 'Version': value} for name, value in versions.items()]
    if version_rows:
        st.dataframe(pd.DataFrame(version_rows), hide_index=True, width='stretch')
    else:
        st.info('Environment versions have not been captured.')
    st.caption('Campaign versions come from the saved timing capture. Helm and chart details are a separate read-only cluster capture dated ' + toolchain.get('captured_date', 'unknown') + '.')

elif page=='Datasets':
    name=st.selectbox('Dataset',list(api.settings()['datasets'])); rows=api.dataset(name); df=pd.DataFrame(rows)
    group='family' if 'family' in df.columns else 'injected_cause'
    metrics([('Records',len(df)),('Scenario groups',df[group].nunique()),('Dataset',name)])
    groups=st.multiselect('Scenario',sorted(df[group].unique()))
    if groups: df=df[df[group].isin(groups)]
    search=st.text_input('Filter by run ID',placeholder='Enter part or all of a run ID',help='Filters the dataset table to matching run IDs.')
    if search: df=df[df['run_id'].fillna('').astype(str).str.contains(search,case=False,regex=False)]
    preferred=['run_id','scenario','family','injected_cause','scheduled','expected_state','nodes','run_error','cleanup_error']
    st.dataframe(df[[c for c in preferred if c in df.columns]],hide_index=True,width='stretch')
    if df.empty:
        st.info('No records match the selected scenario and run ID search.')
