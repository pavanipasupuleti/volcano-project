import os, subprocess, sys, time
from pathlib import Path
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
LIVE_CSV = ROOT / "data" / "live" / "live_runs.csv"
LIVE_RAW = ROOT / "data" / "live" / "raw"
SCENARIOS = [
    ("healthy-01", "healthy"),
    ("cpu-shortage-01", "insufficient_cpu"),
    ("memory-shortage-01", "insufficient_memory"),
    ("cluster-capacity-01", "exceeds_cluster_capacity"),
    ("selector-mismatch-01", "node_selector_mismatch"),
    ("taint-01", "untolerated_taint"),
    ("gang-unsat-01", "gang_min_available"),
]

st.set_page_config(page_title="Live demo", layout="wide")


def baseline(row):
    # Same rule as framework/baseline.py. Uses only what a cluster shows, never the answer key.
    if row["scheduled"] == "True":
        return "healthy"
    msg = row["pod_event_message"] or row["podgroup_message"] or ""
    reason = msg.split("Origin reason is")[-1]
    if "Insufficient cpu" in reason:
        return "insufficient_cpu"
    if "Insufficient memory" in reason:
        return "insufficient_memory"
    if "untolerated taint" in reason:
        return "untolerated_taint"
    if "didn't match Pod's node affinity/selector" in reason:
        return "node_selector_mismatch"
    return "unknown"


def run_one(name, truth):
    # The runner applies any fault setup/teardown (e.g. the taint) by itself.
    run_id = f"live_{name}_{time.strftime('%H%M%S')}"
    res = subprocess.run(
        [sys.executable, "framework/run_scenario.py", name, "--run-id", run_id,
         "--output-csv", str(LIVE_CSV), "--raw-dir", str(LIVE_RAW)],
        cwd=ROOT, capture_output=True, text=True, timeout=180)
    if res.returncode != 0:
        st.warning(f"{name}: runner exited with code {res.returncode}. "
                   f"{(res.stderr or res.stdout)[-300:]}")


def load_live():
    if not LIVE_CSV.exists():
        return pd.DataFrame()
    df = pd.read_csv(LIVE_CSV, dtype=str, keep_default_na=False)
    df["baseline_guess"] = df.apply(baseline, axis=1)
    df["correct"] = df["baseline_guess"] == df["injected_cause"]
    return df


def show(df, table_slot, metric_slot):
    if df.empty:
        table_slot.info("No live runs yet.")
        return
    ok = int(df["correct"].sum())
    with metric_slot.container():
        a, b, c = st.columns(3)
        a.metric("Live runs", len(df))
        b.metric("Correct", ok)
        c.metric("Live accuracy", f"{ok / len(df):.1%}")
    view = df[["run_id", "injected_cause", "baseline_guess", "correct", "scheduled", "pod_states",
               "podgroup_phase", "wall_clock_to_assignment_s", "run_error"]].copy()
    view["correct"] = view["correct"].map({True: "yes", False: "NO"})
    table_slot.dataframe(view, hide_index=True, use_container_width=True)


st.title("Live demo")
st.write("Runs real scenarios on the Kind + KWOK + Volcano cluster. "
         "Results go to `data/live/` and never touch the 210-run dataset.")
st.caption("The guesser here is the baseline. The cause is injected by the scenario, "
           "and the baseline never sees it while guessing.")

c1, c2, c3 = st.columns([2, 1, 1])
choice = c1.selectbox("Scenario", [n for n, _ in SCENARIOS])
run_one_btn = c2.button("Run this scenario")
run_all_btn = c3.button("Run all 7 (about 2.5 min)")

metric_slot = st.empty()
table_slot = st.empty()

if run_one_btn:
    truth = dict(SCENARIOS)[choice]
    with st.spinner(f"Running {choice} on the cluster..."):
        run_one(choice, truth)
elif run_all_btn:
    bar = st.progress(0.0, text="Starting")
    for i, (name, truth) in enumerate(SCENARIOS, 1):
        bar.progress((i - 1) / len(SCENARIOS), text=f"Running {name} ({i}/{len(SCENARIOS)})")
        run_one(name, truth)
        show(load_live(), table_slot, metric_slot)
    bar.progress(1.0, text="Done")

live = load_live()
show(live, table_slot, metric_slot)

if not live.empty:
    st.subheader("What Volcano said in the latest run")
    last = live.iloc[-1]
    st.write("Scenario:", last["scenario"], "| baseline guess:", last["baseline_guess"],
             "| true cause:", last["injected_cause"])
    st.code(last["podgroup_message"] or last["pod_event_message"] or "(no message - nothing was reported)")
    if last["run_error"]:
        st.error(last["run_error"][:400])

if st.button("Reset live results"):
    if LIVE_CSV.exists():
        LIVE_CSV.unlink()
    for f in LIVE_RAW.glob("*.json"):
        f.unlink()
    st.rerun()
