"""The Volcano Streamlit application."""
from html import escape
import json
from pathlib import Path
import sys
import pandas as pd
import streamlit as st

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
    page = st.radio('Navigation', ['Dashboard', 'Jobs', 'Recovery', 'Cluster', 'Experiments', 'Datasets'], label_visibility='collapsed')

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
left, right = st.columns([5, 1])
with left:
    st.title(page)
    st.markdown('Kubernetes cluster')
with right:
    if st.button('Refresh', width='stretch'):
        observe.clear()
        st.rerun()


def live():
    with st.spinner('Reading cluster…'):
        snapshot, error = observe(api.context())
    if error:
        st.error(f"Kubernetes API for `{api.context()}` is unreachable. Live values are hidden.")
        if 'connection refused' in error.lower() or 'operation not permitted' in error.lower():
            st.write('The saved context points to an API endpoint that is not accepting connections. Docker Desktop or the kind control-plane may be stopped, or the context may contain an old API address.')
        else:
            st.write('Check Docker Desktop and the selected Kubernetes context, then press Refresh. Saved experiment and recovery records remain available while the cluster is offline.')
        st.code('kind get clusters\nkubectl config get-contexts\nkubectl --context ' + api.context() + ' get nodes', language='bash')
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
    if 'connection refused' in reason.lower() or 'operation not permitted' in reason.lower():
        return 'The Kubernetes API could not be reached during this run. The failure evidence was retained.'
    return reason if len(reason) < 240 else reason[:237] + '…'


def show_run(run):
    st.caption('Recorded run · ' + run['id'])
    metrics([('Outcome',human(run['status'])),('Actions',run.get('action_count','—')),
             ('Workflow',sec(run.get('elapsed_seconds'))),('Cleanup',human(run.get('cleanup','unknown')))])
    if run.get('cleanup_reason'):
        st.warning(run['cleanup_reason'])
    frames=api.recovery_frames(run['folder'])
    if not frames:
        st.info('No workflow observations were written for this run.')
        st.write(run.get('reason',''))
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
        st.write('**Planner:**',human(plan.get('status','unknown'))); st.caption(plan.get('reason',''))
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
    st.caption(run.get('reason',''))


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
                st.caption('Infrastructure pods are shown separately from workload and experiment pods. “Running” means Kubernetes reports that pod phase; it does not prove an application is healthy.')
            st.caption('Data source: Kubernetes API. This cluster does not currently expose Prometheus CPU usage metrics; the charts show declared requests and scheduler capacity, not live CPU utilization.')
            with st.expander('Current scheduler jobs and workload pods',expanded=True):
                if jobs:
                    st.dataframe(pd.DataFrame([{'Volcano job':j['metadata']['name'],'Namespace':j['metadata'].get('namespace'),
                        'State':j.get('status',{}).get('state',{}).get('phase','Unknown'),
                        'Min available':j.get('spec',{}).get('minAvailable'),
                        'Scheduler':j.get('spec',{}).get('schedulerName','default')} for j in jobs]),hide_index=True,width='stretch')
                else:
                    st.info('No Volcano Job objects are active now. Run one of the isolated recovery scenarios to create a short-lived test workload.')
                if workload:
                    st.dataframe(pd.DataFrame([{'Pod':p['metadata']['name'],'Namespace':p['metadata'].get('namespace'),
                        'Phase':p.get('status',{}).get('phase','Unknown'),'Node':p.get('spec',{}).get('nodeName') or 'Not assigned'}
                        for p in workload]),hide_index=True,width='stretch')
                else:
                    st.info('No application or experiment pods are currently present; cluster system pods are still monitored.')
        st.subheader('Recent recovery runs')
        runs=api.recovery_runs()
        if runs:
            st.dataframe(pd.DataFrame([{'Run':r['id'],'Scenario':api.CASES.get(r.get('case'),human(r.get('case','unknown'))),'Outcome':human(r['status']),
                                       'Actions':r.get('action_count'),'Cleanup':human(r.get('cleanup','unknown'))} for r in runs[:8]]),hide_index=True,width='stretch')
        else:
            st.info('No recovery runs are recorded yet.')
    dashboard_live()

elif page=='Jobs':
    st.caption('Live read-only inspection. Diagnosis gathers fresh Kubernetes evidence; this page does not change or repair existing jobs.')
    @st.fragment(run_every=10)
    def jobs_live():
        snapshot=live()
        if snapshot:
            rows=[{'Job':j['metadata']['name'],'Namespace':j['metadata'].get('namespace'),'Phase':j.get('status',{}).get('state',{}).get('phase','Unknown'),
                   'Minimum group':j.get('spec',{}).get('minAvailable'),'Scheduler':j.get('spec',{}).get('schedulerName','default')} for j in snapshot['jobs']['items']]
            if not rows:
                st.info('No Volcano Job objects are present at this moment. The dashboard will show them when a workload is created.')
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
                    except Exception as error:
                        st.error(str(error))
    jobs_live()

elif page=='Cluster':
    st.caption('Live inventory from the Kubernetes API. CPU values are resource requests and allocatable capacity; CPU utilization metrics are not configured in this cluster.')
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
            st.caption('Configuration in this repository: `deploy/kind-volcano.yaml` and `deploy/kwok-nodes.yaml`. Volcano installation is an environment setup step, not automated by this dashboard.')
    cluster_live()

elif page=='Recovery':
    mode=st.segmented_control('Recovery mode',['Run recovery','Run history'],default='Run recovery')
    if mode=='Run recovery':
        st.caption('Runs one bounded scenario against the configured local cluster: observe → diagnose → plan → validate → repair → observe again → verify cleanup. It creates only owned test resources; it does not repair arbitrary application jobs.')
        case=st.selectbox('Scenario',list(api.CASES),format_func=api.CASES.get)
        if st.button('Start recovery',type='primary'):
            try:
                folder=api.start_recovery(case); st.success('Started '+folder.name)
            except Exception as error:
                st.error(str(error))

        @st.fragment(run_every=3)
        def progress():
            processes=api.dashboard_jobs()
            if not processes:
                st.info('No dashboard recovery process has been started.'); return
            selected=st.selectbox('Execution',range(len(processes)),format_func=lambda i:processes[i]['id'])
            process=processes[selected]; st.write('**Process:**',human(process['status']))
            folders=list((process['folder']/'runs').glob('connected-smoke-*'))
            if folders:
                try:
                    frames=api.recovery_frames(folders[0])
                    st.dataframe(pd.DataFrame([{'Observation':f['sequence'],'Planner':human((f.get('plan') or {}).get('status','observing')),
                                               'Recorded intent':human(f['intent']['action']) if f.get('intent') else '—'} for f in frames]),hide_index=True,width='stretch')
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
                        st.info('Execution or cleanup is in progress. Cleanup may continue after assignment.')
                except json.JSONDecodeError:
                    st.info('Updating evidence…')
            with st.expander('Execution log'):
                log=process['folder']/'runner.log'; st.code(log.read_text()[-12000:] if log.exists() else 'Waiting for process output…')
        progress()
    else:
        runs=api.recovery_runs()
        if runs:
            idx=st.selectbox('Run',range(len(runs)),format_func=lambda i:f"{runs[i]['id']} · {human(runs[i]['status'])}")
            show_run(runs[idx])
        else:
            st.info('No recorded recovery runs available.')

elif page=='Experiments':
    study=st.selectbox('Experiment',['Diagnosis benchmark','Repair policy comparison','Recovery timing'])
    m,t=api.experiments()
    labels={'message_baseline':'Message-only baseline','structural':'Structural diagnosis','without_reservations':'Without resource reservations','without_selectors_taints':'Without selector and taint checks'}
    if study=='Diagnosis benchmark':
        st.caption('All methods are scored on the same held-out snapshots with known causes. Exact-set accuracy means every predicted cause must match the full answer set.')
        rows=[{'Method':labels.get(k,human(k)),'Exact matches':v['total']['exact_correct'],'Scored cases':v['total']['runs'],
               'Exact-set accuracy (%)':round(100*v['total']['exact_accuracy'],1),
               'Cause precision (%)':round(100*v['multilabel']['micro']['precision'],1),
               'Cause recall (%)':round(100*v['multilabel']['micro']['recall'],1),
               'Cause F1 (%)':round(100*v['multilabel']['micro']['f1'],1)} for k,v in m['diagnosis'].items()]
        df=pd.DataFrame(rows)
        st.bar_chart(df.set_index('Method')['Exact-set accuracy (%)'],color='#111827',horizontal=True)
        st.dataframe(df,hide_index=True,width='stretch')
        with st.expander('What do the method names mean?'):
            st.markdown('- **Message-only baseline:** predicts from scheduler message text.\n- **Structural diagnosis:** uses the collected scheduling evidence and supported checks.\n- **Without resource reservations:** removes occupied-capacity accounting.\n- **Without selector and taint checks:** removes node eligibility checks for selectors and taints.')
    elif study=='Repair policy comparison':
        st.caption('Snapshot v3 · modeled placement outcomes')
        labels={'no_action':'Untreated workloads','fixed_one_node':'Single-node policy','evidence_driven':'Constraint-aware policy'}
        df=pd.DataFrame([{'Policy':labels[r['method']],'Feasible':r['modeled_feasible'],'Infeasible':r['modeled_infeasible'],'Refused':r['refused'],'Cases':r['blocked_cases']} for r in m['recovery_comparison']])
        st.bar_chart(df.set_index('Policy')[['Feasible','Infeasible','Refused']],horizontal=True); st.dataframe(df,hide_index=True,width='stretch')
    else:
        st.caption('Recorded mixed-fault campaign · scheduling assignment')
        total=next(x for x in t['summary'] if x['metric']=='workflow_wall_s')
        metrics([('Completed repairs',f"{t['outcomes'].get('successful_repair',0)}/{t['attempted_runs']}"),('Median workflow',sec(total['median'])),('Verified cleanup',f"{t['cleanup_verified']}/{t['attempted_runs']}")])
        df=pd.DataFrame(t['rows']); st.bar_chart(df.set_index('repetition')[['workflow_wall_s','first_action_to_assignment_observed_s']],color=['#3778f6','#34b89b'])
        st.dataframe(df[['run_id','status','action_count','workflow_wall_s','cleanup_s']],hide_index=True,width='stretch')

elif page=='Datasets':
    name=st.selectbox('Dataset',list(api.settings()['datasets'])); rows=api.dataset(name); df=pd.DataFrame(rows)
    group='family' if 'family' in df.columns else 'injected_cause'
    metrics([('Records',len(df)),('Scenario groups',df[group].nunique()),('Dataset',name)])
    groups=st.multiselect('Scenario',sorted(df[group].unique()))
    if groups: df=df[df[group].isin(groups)]
    search=st.text_input('Search run ID',placeholder='Type or paste a run ID')
    if search: df=df[df['run_id'].fillna('').astype(str).str.contains(search,case=False,regex=False)]
    preferred=['run_id','scenario','family','injected_cause','scheduled','expected_state','nodes','run_error','cleanup_error']
    st.dataframe(df[[c for c in preferred if c in df.columns]],hide_index=True,width='stretch')
    if df.empty:
        st.info('No records match the selected scenario and run ID search.')
