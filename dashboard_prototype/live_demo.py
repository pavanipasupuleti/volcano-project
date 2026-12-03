"""Latest-only live demo. Historical datasets are never output destinations."""
import csv
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
import streamlit as st
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import config
import diagnoser
import baseline_detector
OUT = ROOT / "outputs" / "dashboard_demo"


def records(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def catalog(dataset):
    path = config.SCENARIO_CATALOG if dataset == "v1" else ROOT / "data/v2/v2_catalog.csv"
    rows = records(path)
    return [r for r in rows if r["scenario"] != "v2-healthy-4pod-2cpu"
            and not (dataset == "default" and r["injected_cause"] == "gang_min_available")]


def execute(dataset, scenario, count):
    if (ROOT / "LIVE_EXPERIMENTS_PAUSED").exists():
        raise RuntimeError("Live experiments are paused pending safety review")
    allowed = {r["scenario"] for r in catalog(dataset)}
    if scenario not in allowed or count not in range(1, 6):
        raise ValueError("Invalid demo selection")
    from execution_scope import ExecutionScope
    from experiment_lock import experiment_lock
    scope = ExecutionScope(os.environ.get("VOLCANO_CONTEXT"), os.environ.get("VOLCANO_NAMESPACE"))
    subprocess.run(scope.command("get", "nodes", "--request-timeout=10s", cluster_scoped=True), capture_output=True, text=True, check=True)
    (ROOT / "outputs").mkdir(exist_ok=True)
    # This lock protects dashboard files only. Child runners take the live lock.
    dashboard_lock = experiment_lock(ROOT / "outputs" / "dashboard-files.lock")
    dashboard_lock.__enter__()
    try:
        if OUT.is_symlink():
            raise RuntimeError("Demo folder must not be a symbolic link")
        OUT.mkdir(exist_ok=True)
        marker = OUT / ".demo-only"
        if any(OUT.iterdir()) and not marker.exists():
            raise RuntimeError("Folder contains unmarked files; refusing to replace them")
        # Delete only the files this demo owns, never historical experiment folders.
        import shutil
        for name in ("latest.csv", "raw", "plan.csv", "selection.json", "runner.log"):
            p = OUT / name
            if p.is_symlink() or p.is_file():
                p.unlink()
            elif p.is_dir():
                shutil.rmtree(p)
        marker.write_text("Disposable dashboard demo results only\n")
        (OUT / "selection.json").write_text(json.dumps(dict(dataset=dataset, scenario=scenario, count=count)))
        py = str(ROOT / ".venv/bin/python")
        common = ["--context", scope.context, "--namespace", scope.namespace, "--output-csv", str(OUT / "latest.csv"), "--raw-dir", str(OUT / "raw"), "--wait", "20"]
        if dataset == "default":
            commands = [[py, "src/run_default.py", "--only", scenario, "--per-scenario", str(count), *common]]
        elif dataset == "v2":
            with open(OUT / "plan.csv", "w", newline="") as f:
                w = csv.writer(f); w.writerow(["scenario", "run_id"])
                for i in range(count):
                    w.writerow([scenario, "demo-" + uuid.uuid4().hex[:12]])
            commands = [[py, "src/run_v2.py", "--plan", str(OUT / "plan.csv"), *common]]
        else:
            commands = [[py, "src/run_scenario.py", scenario, "--run-id", "demo-" + uuid.uuid4().hex[:12], *common] for _ in range(count)]
        with open(OUT / "runner.log", "w") as log:
            for command in commands:
                p = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
                if p.returncode:
                    raise RuntimeError("Experiment runner failed. See the run log below.")
    finally:
        dashboard_lock.__exit__(None, None, None)


def render():
    st.subheader("Run one scenario on the cluster")
    ds = st.selectbox("Scenario set / scheduler", ["v1", "v2", "default"],
                      format_func=lambda x: {"v1":"v1 scenarios · Volcano", "v2":"v2 scenarios · Volcano", "default":"Default Kubernetes scheduler"}[x])
    cat = catalog(ds)
    cls = st.selectbox("Class", sorted({r["injected_cause"] for r in cat}), format_func=lambda x:x.replace("_", " ").capitalize())
    sc = st.selectbox("Scenario", [r["scenario"] for r in cat if r["injected_cause"] == cls])
    count = st.number_input("Runs in this demo", 1, 5, 1)
    if st.button("Run selected scenario", type="primary"):
        try:
            with st.spinner("Running on the cluster and collecting evidence…"):
                execute(ds, sc, int(count))
        except Exception as e:
            st.error(str(e))
    selection = OUT / "selection.json"
    result = OUT / "latest.csv"
    if not selection.exists() or not result.exists():
        st.info("Select a scenario and run it to see a diagnosis.")
        return
    meta = json.loads(selection.read_text())
    if meta.get("dataset") != ds or meta.get("scenario") != sc:
        st.info("No current result for this selection. Run it to replace the previous demo.")
        return
    rows = records(result)
    if not rows:
        st.warning("No completed evidence rows yet.")
        return
    truth = {cls}
    if ds != "v1":
        t = next(r for r in records(ROOT / "data/v2/v2_truth.csv") if r["scenario"] == sc)
        truth = {x for x in (t["cause_1"], t["cause_2"]) if x} or {"healthy"}
    evaluated=[]
    for r in rows:
        d=diagnoser.diagnose({k:r.get(k, "") for k in diagnoser.EVIDENCE_COLS})
        named=set(d["causes"]) or {d["primary"]}
        valid=not(r.get("run_error") or r.get("cleanup_error"))
        evaluated.append((r,d,valid,bool(named & truth),truth <= named))
    valid=[x for x in evaluated if x[2]]
    a,b,c=st.columns(3)
    a.metric("Completed / requested", f"{len(rows)} / {meta['count']}")
    if valid:
        any_n=sum(x[3] for x in valid); all_n=sum(x[4] for x in valid)
        b.metric("At least one cause correct", f"{any_n}/{len(valid)} · {any_n/len(valid):.0%}")
        c.metric("All causes correct", f"{all_n}/{len(valid)} · {all_n/len(valid):.0%}")
    else:
        st.error("No valid runs to score.")
    st.caption("Percentages describe this demo only, not the research evaluation. Failed runs are excluded from scoring.")
    if len(valid)!=len(rows):
        st.warning(f"{len(rows)-len(valid)} runs had execution or cleanup errors.")
    idx=st.selectbox("Inspect demo run", range(len(rows)), format_func=lambda i:f"Run {i+1}")
    r,d,ok,any_ok,all_ok=evaluated[idx]
    st.write("**Diagnosis:**", d["primary"].replace("_", " "))
    st.write("**Why:**", d["reason"])
    st.write("**Expected causes (used only for scoring):**", ", ".join(sorted(truth)))
    st.write("**Result:**", "Run error — not scored" if not ok else "All causes correct" if all_ok else "Partially correct" if any_ok else "Incorrect")
    with st.expander("Scheduling evidence and baseline comparison"):
        st.write("Scheduled:", r.get("scheduled"), "Pod state:", r.get("pod_states"), "PodGroup:", r.get("podgroup_phase"))
        st.code(r.get("pod_event_message") or r.get("podgroup_message") or "No scheduling message recorded")
        st.write("Baseline prediction:", baseline_detector.predict(r))
        if r.get("run_error") or r.get("cleanup_error"):
            st.error(r.get("run_error", "") + " " + r.get("cleanup_error", ""))
    with st.expander("Run log"):
        if (OUT / "runner.log").exists():
            st.code((OUT / "runner.log").read_text())
