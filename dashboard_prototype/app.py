"""Review dashboard (read-only). Shows REAL recorded experiment data and runs the project's REAL
baseline detector and diagnoser on it. It does not contact a cluster, does not write any file and
performs no recovery. Recovery is not implemented in the project; only the draft recovery label
stored in the dataset is displayed, marked as a draft."""
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import baseline_detector as bd  # noqa: E402  (project code, imported read-only)
import diagnoser as dg  # noqa: E402

TITLE = "A Volcano-Based Framework for Detection and Recovery of Kubernetes Scheduling Problems"
st.set_page_config(page_title="Volcano Review Dashboard", layout="wide")
st.title(TITLE)
mode = st.sidebar.radio("Mode", ["Live demo", "Recorded results"])
if mode == "Live demo":
    from live_demo import render
    render()
    st.stop()


def read(path):
    with open(ROOT / path, newline="") as f:
        return list(csv.DictReader(f))


@st.cache_data
def load(dataset):
    """Return list of dicts: run row + truth_class + truth_causes (set) + recovery_draft."""
    out = []
    if dataset == "v1":
        truth = {r["run_id"]: r for r in read("data/processed/v1_truth.csv")}
        for r in read("data/processed/v1_evidence.csv"):
            t = truth[r["run_id"]]
            r.update(scenario=r["run_id"].rsplit("_r", 1)[0], truth_class=t["injected_cause"],
                     truth_causes={t["injected_cause"]}, recovery_draft=t["expected_recovery_draft"])
            out.append(r)
    else:
        tr = {r["scenario"]: r for r in read("data/v2/v2_truth.csv")}
        f = "data/v2/v2_runs.csv" if dataset == "v2" else "data/v2/default_runs.csv"
        for r in read(f):
            t = tr[r["scenario"]]
            r.update(truth_class=t["class"], recovery_draft=t["expected_recovery_draft"],
                     truth_causes={c for c in (t["cause_1"], t["cause_2"]) if c} or {"healthy"})
            out.append(r)
    for r in out:
        r["baseline"] = bd.predict(r)
        d = dg.diagnose({k: r.get(k, "") for k in dg.EVIDENCE_COLS})
        r["diag"], r["diag_causes"], r["diag_reason"] = d["primary"], d["causes"], d["reason"]
        named = set(d["causes"]) or {d["primary"]}
        r["base_ok"] = r["baseline"] in r["truth_causes"]
        r["diag_any"] = bool(r["truth_causes"] & (named | {d["primary"]}))
        r["diag_all"] = r["truth_causes"] <= named or r["truth_causes"] <= {d["primary"]}
    return out


NAMES = {"v1": "Dataset v1 - 7 scenario classes (210 runs, Volcano)",
         "v2": "Dataset v2 - 8 classes incl. mixed-cause (27 scenarios, 120 runs, Volcano)",
         "default": "Default scheduler comparison (69 runs, not Volcano)"}
choice = st.sidebar.radio("Dataset", list(NAMES), format_func=NAMES.get)
page = st.sidebar.radio("Page", ["Results", "Failure classification", "Run explorer",
                                 "Try the diagnoser", "Architecture & status"])
rows = load(choice)
df = pd.DataFrame(rows)
st.sidebar.caption("Source: " + {"v1": "data/processed/v1_*.csv", "v2": "data/v2/v2_runs.csv + v2_truth.csv",
                                 "default": "data/v2/default_runs.csv + v2_truth.csv"}[choice])


def per_class(d):
    g = d.groupby("truth_class")
    t = pd.DataFrame({"runs": g.size(),
                      "baseline accuracy": g["base_ok"].mean(),
                      "diagnoser: names a true cause": g["diag_any"].mean(),
                      "diagnoser: names all causes": g["diag_all"].mean()})
    return t


if page == "Results":
    st.subheader(NAMES[choice])
    n = len(df)
    sched = int((df["scheduled"] == "True").sum())
    c = st.columns(5)
    c[0].metric("Recorded runs", n)
    c[1].metric("Scheduled", sched)
    c[2].metric("Not scheduled (failures)", n - sched)
    c[3].metric("Baseline accuracy", f"{df['base_ok'].mean():.1%}")
    c[4].metric("Diagnoser accuracy", f"{df['diag_any'].mean():.1%}",
                f"all causes: {df['diag_all'].mean():.1%}", delta_color="off")
    st.caption("Scheduling success rate = scheduled / runs = "
               f"{sched / n:.1%} (scenarios are deliberately faulty, so this is not a health measure). "
               "Accuracy = share of runs where the detector named the injected cause.")
    if choice == "default":
        st.warning("The default scheduler words its messages differently and has no PodGroup. The rules "
                   "were designed for Volcano, so lower scores here are expected.")
    t = per_class(df)
    st.subheader("Accuracy per class")
    st.dataframe(t.style.format({k: "{:.0%}" for k in t.columns if k != "runs"}), width="stretch")
    st.bar_chart(t[["baseline accuracy", "diagnoser: names a true cause"]])
    st.subheader("Accuracy per scenario")
    s = df.groupby(["truth_class", "scenario"]).agg(runs=("run_id", "count"), baseline=("base_ok", "mean"),
                                                    diagnoser=("diag_any", "mean")).reset_index()
    st.dataframe(s.style.format({"baseline": "{:.0%}", "diagnoser": "{:.0%}"}), hide_index=True,
                 width="stretch")

elif page == "Failure classification":
    st.subheader("Diagnosed failure causes - " + NAMES[choice])
    fails = df[df["scheduled"] != "True"]
    st.bar_chart(fails["diag"].value_counts().rename("diagnosed failures"))
    a, b = st.columns(2)
    for col, key, title in ((a, "baseline", "Baseline detector"), (b, "diag", "Diagnoser")):
        conf = pd.crosstab(df["truth_class"], df[key])
        col.markdown(f"**{title}: confusion matrix** (rows = injected cause, columns = guess)")
        col.dataframe(conf, width="stretch")
    st.caption("Mixed-cause runs have two injected causes, so they appear as their own row.")

elif page == "Run explorer":
    st.subheader("From raw evidence to diagnosis")
    scn = st.selectbox("Scenario", sorted(df["scenario"].unique()))
    sub = df[df["scenario"] == scn]
    rid = st.selectbox("Run", list(sub["run_id"]))
    r = next(x for x in rows if x["run_id"] == rid)
    st.markdown(f"**Injected cause (answer key):** `{', '.join(sorted(r['truth_causes']))}`  \n"
                f"**Scheduled:** `{r['scheduled']}` &nbsp; **PodGroup phase:** `{r['podgroup_phase'] or '-'}`")
    st.markdown("**Scheduler evidence the detectors see**")
    st.code(r["pod_event_message"] or "(no pod event)")
    st.code(r["podgroup_message"] or "(no PodGroup message)")
    st.success(f"Baseline detector: {r['baseline']}   |   Diagnoser: {r['diag']}  ({r['diag_reason']})")
    st.caption(f"Draft recovery idea stored with this scenario: {r['recovery_draft']} "
               "(a DRAFT label in the dataset - not executed by any code).")

elif page == "Try the diagnoser":
    st.subheader("Run the project's real diagnoser on a message you type")
    ex = ("0/5 nodes are unavailable: 5 Insufficient cpu.")
    msg = st.text_area("Pod event message", ex)
    pg = st.text_input("PodGroup message (optional)", "")
    sched = st.checkbox("Pod was scheduled", False)
    row = {"scheduled": str(sched), "pod_states": "Pending", "podgroup_phase": "Inqueue",
           "podgroup_message": pg, "pod_event_message": msg, "run_error": ""}
    d = dg.diagnose(row)
    st.write("**Baseline:**", bd.predict(row), "  **Diagnoser:**", d["primary"], "  **All causes:**", d["causes"])
    st.caption(d["reason"] + ". This only runs the classification function; nothing touches a cluster.")

else:
    st.subheader("Architecture")
    st.graphviz_chart("""digraph G { rankdir=LR; node [shape=box, style=rounded, fontsize=11];
 a [label="Scenario YAML"]; b [label="kubectl apply\\n(run_scenario / run_v2)"];
 c [label="Kubernetes + Volcano\\n(kind + KWOK nodes)"]; d [label="Evidence capture\\n(events, PodGroup)"];
 e [label="Baseline detector"]; f [label="Diagnoser"]; g [label="Scoring"];
 r [label="Recovery + retry\\n(NOT IMPLEMENTED)", style="rounded,dashed"];
 a->b->c->d->e->g; d->f->g; f->r [style=dashed]; }""")
    st.table(pd.DataFrame([
        ["Fault injection, evidence capture", "Implemented"],
        ["Baseline detector", "Implemented"],
        ["Rule-based diagnoser", "Implemented"],
        ["Scoring / evaluation", "Implemented"],
        ["Default-scheduler comparison", "Implemented"],
        ["Live monitoring of a running cluster", "Not implemented"],
        ["Recovery, retry, rescheduling", "Not implemented (draft labels only)"]],
        columns=["Component", "Status"]))
    st.caption("Replay of recorded results; the live cluster is only used when you run make demo / make all.")
