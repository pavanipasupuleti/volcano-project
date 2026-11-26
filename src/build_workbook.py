#!/usr/bin/env python3
"""Build dataset/volcano_datasets.xlsx: every dataset of the project in one readable workbook.
Re-runs nothing and changes no source file. Refuses to overwrite.
  .venv/bin/python src/build_workbook.py"""
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

OUT = Path("dataset/volcano_datasets.xlsx")
if OUT.exists():
    sys.exit(f"{OUT} already exists. No changes made.")


def read(p):
    with open(p, newline="") as f:
        return list(csv.DictReader(f))


runs = read("dataset/runs.csv")
msgs = {(r["dataset"], r["run_id"]): r for r in read("dataset/messages.csv")}
labs = {(r["dataset"], r["run_id"]): r for r in read("dataset/labels.csv")}
scen = read("dataset/scenarios.csv")
v1_cat = read("scenarios/v1/scenario_catalog.csv")
v2_runs_full = {r["run_id"]: r for r in read("data/v2/v2_runs.csv")}
v1_runs_full = {r["run_id"]: r for r in read("data/processed/runs.csv")}
live = read("data/live/live_runs.csv")
ext = read("data/external/pod_scheduling_defects.csv") if Path("data/external/pod_scheduling_defects.csv").is_file() else []

HEAD = PatternFill("solid", fgColor="1F4E78")
ANSWER = PatternFill("solid", fgColor="E2EFDA")


def sheet(wb, title, header, rows, widths=None, answer_cols=()):
    ws = wb.create_sheet(title)
    ws.append(header)
    for r in rows:
        ws.append(r)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = HEAD
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for i, h in enumerate(header, 1):
        w = (widths or {}).get(h, min(max(len(str(h)) + 2, 12), 28))
        ws.column_dimensions[get_column_letter(i)].width = w
        if h in answer_cols:
            for row in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                row[0].fill = ANSWER
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return ws


wb = Workbook()
wb.remove(wb.active)

# ---------- 1. Overview ----------
by_ds = Counter(r["dataset"] for r in runs)
cls_by_ds = defaultdict(Counter)
for (d, rid), l in labs.items():
    cls_by_ds[d][l["true_class"]] += 1
overview = [
    ["v1", "Development set", "Volcano", by_ds["v1"], "7 scenarios x 30 runs. Used to write the diagnoser rules.", "runs_v1"],
    ["v2", "Test set (held out)", "Volcano", by_ds["v2"], "8 classes x 15 runs, 27 scenarios incl. mixed causes. Scored once.", "runs_v2"],
    ["v2_default", "Comparison", "Default Kubernetes", by_ds["v2_default"], "v2 scenarios without gang, 3 runs each.", "runs_v2_default"],
    ["live", "Dashboard demo", "Volcano", len(live), "Runs made from the live-demo page. Not part of scoring.", "runs_live"],
    ["external", "Motivation", "n/a", len(ext), "Pod-scheduling defects from a published Kubernetes defect dataset.", "external_defects"],
]
ws = sheet(wb, "Overview", ["dataset", "role", "scheduler", "runs / rows", "description", "sheet"], overview,
           widths={"description": 70, "role": 20, "scheduler": 20, "sheet": 20})
ws.append([])
ws.append(["Green columns hold the ANSWER KEY (true cause). A diagnoser must never read them."])
ws.append(["Sheets: scenarios_v1, scenarios_v2 (settings) | runs_* (evidence + key) | class_counts | results | data_dictionary"])

# ---------- 2. Scenarios ----------
sheet(wb, "scenarios_v1", ["scenario", "injected_cause", "setup_script", "teardown_script", "description"],
      [[r["scenario"], r["injected_cause"], r["setup_script"], r["teardown_script"], r["description"]] for r in v1_cat],
      widths={"scenario": 24, "injected_cause": 26, "description": 90})
sf = ["scenario", "class", "cause_1", "cause_2", "pods", "cpu", "memory_gib", "selector", "taint", "expected_recovery_draft"]
sheet(wb, "scenarios_v2", sf, [[r[k] for k in sf] for r in scen],
      widths={"scenario": 28, "class": 26, "cause_1": 24, "cause_2": 24, "expected_recovery_draft": 48})

# ---------- 3. Runs (evidence + key side by side, for reading) ----------
cols = ["run_id", "scenario", "scheduler", "time_utc", "scheduled", "pod_states", "podgroup_phase",
        "podgroup_message", "pod_event_message", "run_error", "audit_note",
        "true_class", "cause_1", "cause_2", "n_causes"]
widths = {"run_id": 34, "scenario": 26, "time_utc": 22, "podgroup_message": 70, "pod_event_message": 60,
          "audit_note": 30, "true_class": 26, "cause_1": 24, "cause_2": 24}
for ds, name in (("v1", "runs_v1"), ("v2", "runs_v2"), ("v2_default", "runs_v2_default")):
    rows = []
    for r in runs:
        if r["dataset"] != ds:
            continue
        k = (ds, r["run_id"])
        m, l = msgs[k], labs[k]
        scenario = r["scenario"]
        if ds == "v1" and not scenario:
            scenario = v1_runs_full[r["run_id"]]["scenario"]
        rows.append([r["run_id"], scenario, r["scheduler"], r["time_utc"], r["scheduled"], r["pod_states"],
                     r["podgroup_phase"], m["podgroup_message"], m["pod_event_message"], r["run_error"],
                     r["audit_note"], l["true_class"], l["cause_1"], l["cause_2"], l["n_causes"]])
    sheet(wb, name, cols, rows, widths=widths, answer_cols=("true_class", "cause_1", "cause_2", "n_causes"))

lc = ["run_id", "scenario", "injected_cause", "scheduled", "time_utc", "pod_states", "podgroup_phase",
      "podgroup_message", "pod_event_message", "run_error"]
sheet(wb, "runs_live", lc, [[r[k] for k in lc] for r in live], widths=widths, answer_cols=("injected_cause",))

# ---------- 4. Class counts ----------
classes = ["healthy", "insufficient_cpu", "insufficient_memory", "exceeds_cluster_capacity",
           "node_selector_mismatch", "untolerated_taint", "gang_min_available", "mixed_cause"]
sheet(wb, "class_counts", ["class", "v1", "v2", "v2_default"],
      [[c, cls_by_ds["v1"][c], cls_by_ds["v2"][c], cls_by_ds["v2_default"][c]] for c in classes]
      + [["TOTAL", by_ds["v1"], by_ds["v2"], by_ds["v2_default"]]], widths={"class": 28})

# ---------- 5. Results ----------
res = [
    ["Baseline (message text)", "v1", 210, 150, "71.4%", "Fails exceeds_cluster_capacity (0/30) and gang_min_available (0/30)"],
    ["Diagnoser (frozen)", "v1 (development)", 210, 210, "100%", "Rules were written from this set"],
    ["Diagnoser (frozen)", "v2 test, any injected cause named", 120, 115, "96%", "5 misses = infeasible healthy-4pod scenario"],
    ["Diagnoser (frozen)", "v2 test, all injected causes named", 120, 100, "83%", "Mixed causes: only one of two named (0/15)"],
    ["Diagnoser (frozen)", "v2 test excl. 5 infeasible runs, any cause", 115, 115, "100%", "Audit written after scoring"],
    ["Baseline (message text)", "v2 single-cause (105)", 105, 70, "66.7%", "Same two blind spots"],
    ["Diagnoser (frozen)", "v2 single-cause (105)", 105, 100, "95.2%", "100/100 excluding the 5 infeasible runs"],
    ["Diagnoser (frozen)", "v2_default (default scheduler), any cause", 69, 45, "65%", "Fails exceeds_cluster_capacity and node_selector_mismatch (message wording differs)"],
]
sheet(wb, "results", ["method", "evaluated on", "runs", "correct", "accuracy", "note"], res,
      widths={"method": 26, "evaluated on": 44, "note": 80})

# ---------- 6. External ----------
if ext:
    ef = ["Source Row", "Link", "Title", "Defect Category", "Consequence", "Fix"]
    sheet(wb, "external_defects", ef, [[r[k] for k in ef] for r in ext],
          widths={"Link": 60, "Title": 70, "Consequence": 22, "Fix": 30})

# ---------- 7. Data dictionary ----------
dd = [
    ["run_id", "Unique id of the run inside its dataset"],
    ["scenario", "Scenario name (settings in scenarios_v1 / scenarios_v2)"],
    ["scheduler", "volcano or default (Kubernetes default scheduler)"],
    ["time_utc", "When the run was recorded"],
    ["scheduled", "true/false: all pods bound to nodes"],
    ["pod_states", "Pod phases seen, joined with |"],
    ["podgroup_phase", "Volcano PodGroup phase (empty for default scheduler)"],
    ["podgroup_message", "Message on the Volcano PodGroup (evidence)"],
    ["pod_event_message", "Scheduler event / PodScheduled message (evidence)"],
    ["run_error", "Non-empty if the run itself failed (infrastructure)"],
    ["audit_note", "Set when the scenario was later found infeasible"],
    ["true_class / cause_1 / cause_2 / n_causes", "ANSWER KEY: injected class and cause(s); cause_2 only for mixed_cause"],
    ["injected_cause", "ANSWER KEY name used in v1 catalog and live runs"],
    ["pods, cpu, memory_gib, selector, taint", "Scenario settings: pods, CPU and memory per pod, node selector, node taint"],
    ["expected_recovery_draft", "DRAFT fix idea, not validated, not ground truth"],
]
sheet(wb, "data_dictionary", ["column", "meaning"], dd, widths={"column": 40, "meaning": 100})

wb.save(OUT)
print("wrote", OUT, [s.title for s in wb])
