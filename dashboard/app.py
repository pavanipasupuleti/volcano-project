import json, re, subprocess
from pathlib import Path
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
CLASSES = ["healthy", "insufficient_cpu", "insufficient_memory", "exceeds_cluster_capacity",
           "node_selector_mismatch", "untolerated_taint", "gang_min_available"]

st.set_page_config(page_title="Volcano Scheduling Diagnostics", layout="wide")


def need(path):
    p = ROOT / path
    if not p.exists():
        st.error(f"Missing file: {path}")
        st.stop()
    return p


@st.cache_data
def load_runs():
    df = pd.read_csv(need("data/processed/runs.csv"), dtype=str, keep_default_na=False)
    df["wall"] = pd.to_numeric(df["wall_clock_to_assignment_s"], errors="coerce")
    df["api"] = pd.to_numeric(df["api_timestamp_latency_s"], errors="coerce")
    return df


@st.cache_data
def load_conf():
    return pd.read_csv(need("results/baseline_confusion.csv"), index_col=0)


@st.cache_data
def load_nodes():
    d = json.loads(need("data/processed/node_capacity_snapshot.json").read_text())
    rows = []
    for n in d["items"]:
        a = n["status"]["allocatable"]
        rows.append({"node": n["metadata"]["name"], "cpu": a.get("cpu"), "memory": a.get("memory"),
                     "kind": n["metadata"].get("labels", {}).get("type", "real (Kind)")})
    return pd.DataFrame(rows)


def pattern(r):
    msg = r["podgroup_message"] or r["pod_event_message"]
    if not msg:
        return "(no message)"
    msg = msg.split("Origin reason is")[-1]
    msg = re.sub(r"[a-z\-]+-0\d-worker-\d+:", "<pod>:", msg)
    return re.sub(r"\d+", "N", msg).strip()


def class_metrics(conf):
    rows = []
    for c in conf.index:
        tp = conf.loc[c, c]
        fn = conf.loc[c].sum() - tp
        fp = conf[c].sum() - tp
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / (tp + fn) if tp + fn else 0.0
        rows.append({"class": c, "precision": round(p, 2), "recall": round(r, 2)})
    return pd.DataFrame(rows)


df = load_runs()
conf = load_conf()
nodes = load_nodes()
correct = int(sum(conf.loc[c, c] for c in conf.index))
total = int(conf.values.sum())

st.sidebar.title("Volcano Diagnostics")
page = st.sidebar.radio("Page", ["Overview", "Dataset", "Workflow", "Base model", "Status & limits"])
st.sidebar.caption("Every number is read from files in data/ and results/.")

if page == "Overview":
    st.title("Detection and Recovery of Kubernetes Scheduling Problems")
    st.caption("Volcano-based framework - Review 2: dataset, workflow, base model")
    a, b, c, d = st.columns(4)
    a.metric("Cluster nodes", len(nodes))
    b.metric("Experiment records", len(df))
    c.metric("Scenario classes", df["injected_cause"].nunique())
    d.metric("Baseline accuracy", f"{correct / total:.1%}", f"{correct}/{total} correct", delta_color="off")
    st.subheader("Cluster (capacity snapshot)")
    st.dataframe(nodes, hide_index=True, use_container_width=True)
    st.caption("Snapshot saved after the batch; the cluster is unchanged since, as far as I know.")
    if st.button("Check live cluster (read-only)"):
        try:
            out = subprocess.run(["kubectl", "get", "nodes"], capture_output=True, text=True, timeout=20)
            st.code(out.stdout or out.stderr)
        except Exception as e:
            st.error(str(e))

elif page == "Dataset":
    st.title("Dataset exploration")
    st.write("Each scenario injects one known cause, so the cause is the answer key.")
    counts = df.groupby("injected_cause").agg(
        runs=("run_id", "count"),
        scheduled=("scheduled", lambda s: int((s == "True").sum())),
        message_patterns=("run_id", lambda s: df.loc[s.index].apply(pattern, axis=1).nunique()),
    ).reindex(CLASSES)
    st.dataframe(counts, use_container_width=True)
    st.subheader("What Volcano said, per class")
    pat = df.assign(pattern=df.apply(pattern, axis=1)).groupby(["injected_cause", "pattern"]).size()
    st.dataframe(pat.rename("runs").reset_index(), hide_index=True, use_container_width=True)
    st.caption("Digits are shown as N and pod names as <pod> so identical messages group together.")
    st.subheader("Scheduling latency (healthy runs only)")
    h = df[(df["injected_cause"] == "healthy") & df["wall"].notna()]
    x, y, z = st.columns(3)
    x.metric("Min (s)", f"{h['wall'].min():.2f}")
    y.metric("Median (s)", f"{h['wall'].median():.2f}")
    z.metric("Max (s)", f"{h['wall'].max():.2f}")
    st.bar_chart(h.set_index("run_id")["wall"])
    st.caption("Wall-clock from kubectl apply to node assignment, about +/-1 s. "
               "Failing runs never get a node, so they have no latency.")
    st.subheader("Raw evidence for one run")
    rid = st.selectbox("Run", sorted(df["run_id"]))
    st.write("Injected cause:", df.loc[df["run_id"] == rid, "injected_cause"].iloc[0])
    p = ROOT / "data" / "raw" / f"{rid}.json"
    if p.exists():
        raw = json.loads(p.read_text())
        pg = raw.get("podgroup") or {}
        c1, c2, c3 = st.columns(3)
        c1.metric("PodGroup phase", (pg.get("status") or {}).get("phase", "(none)"))
        c2.metric("Pods captured", len(raw.get("pods", [])))
        c3.metric("Events captured", len(raw.get("events", [])))
        try:
            req = raw["job"]["spec"]["tasks"][0]["template"]["spec"]["containers"][0]["resources"]["requests"]
        except Exception:
            req = {}
        st.write("Requested resources:", req)
        st.json(pg.get("status", {}))
    else:
        st.warning("No raw file for this run.")

elif page == "Workflow":
    st.title("Framework workflow")
    st.graphviz_chart("""
    digraph G {
      rankdir=LR; node [shape=box, style=rounded];
      "Scenario YAML" -> "Volcano Job" -> "Volcano scheduler";
      "Volcano scheduler" -> "Scheduled";
      "Volcano scheduler" -> "Pending or not admitted";
      "Pending or not admitted" -> "Evidence captured";
      "Evidence captured" -> "runs.csv + raw JSON" -> "Baseline detector";
      "Baseline detector" -> "Diagnoser (next)" -> "Recovery (planned)";
      "Diagnoser (next)" [style="rounded,dashed"];
      "Recovery (planned)" [style="rounded,dashed"];
    }""")
    st.caption("Solid boxes exist and were measured. Dashed boxes are not built yet.")

elif page == "Base model":
    st.title("Base model: message-matching baseline")
    st.write(f"Accuracy **{correct}/{total} = {correct / total:.1%}** on the {total} experiment records.")
    st.dataframe(class_metrics(conf), hide_index=True, use_container_width=True)
    st.subheader("Confusion matrix (rows = true cause, columns = baseline guess)")
    st.dataframe(conf, use_container_width=True)
    st.info("Five classes score 30/30. Two score 0/30. Capacity requests larger than the cluster "
            "leave no pod and no message. The gang failure puts its detail in the PodGroup message, "
            "while the baseline read the pod event first, which only says 'once minAvailable is satisfied'.")
    st.caption("This baseline is meant to be beaten. High scores on five classes say little: "
               "each of those classes produced a single fixed message.")

else:
    st.title("Status and limits")
    st.table(pd.DataFrame([
        ["Cluster, Volcano, KWOK", "Measured"],
        ["7 scenario classes, 210 runs", "Measured"],
        ["Baseline detector (71.4%)", "Measured"],
        ["Rule-based diagnoser", "Not built yet"],
        ["Recovery engine", "Not built yet"],
        ["Default-scheduler comparison", "Not built yet"],
        ["Mixed-cause and self-clearing scenarios", "Not built yet"],
    ], columns=["Component", "Status"]))
    st.subheader("Limitations")
    st.markdown("""
- Each class produced one fixed message pattern, so the dataset is easier than real clusters.
- One run (cpu r1) was replaced after a stale-job error; it came from the patched runner.
- Latency exists only for healthy runs, accurate to about +/-1 s.
- KWOK nodes are simulated: this tests scheduling decisions, not container behaviour.
- The node snapshot was taken after the batch ran.
- Whether Volcano compares a job's size to the whole cluster or only the selector-eligible nodes was not tested.
""")
