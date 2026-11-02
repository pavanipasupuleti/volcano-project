import csv, hashlib, re, collections
from pathlib import Path

SRC = Path("data/processed/runs.csv")
EVID = Path("data/processed/v1_evidence.csv")
TRUTH = Path("data/processed/v1_truth.csv")
SUMMARY = Path("results/v1_evidence_variants.csv")

for p in (EVID, TRUTH, SUMMARY):
    if p.exists():
        raise SystemExit(f"{p} already exists. No changes made; inspect it first.")

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

before = sha(SRC)
rows = list(csv.DictReader(SRC.open()))
assert len(rows) == 210, f"expected 210 rows, found {len(rows)}"

def norm(s):
    s = re.sub(r"[a-z\-]+-0\d-worker-\d+", "<pod>", s)
    s = re.sub(r"kwok-node-\d", "<node>", s)
    return re.sub(r"\d+", "N", s)

# Draft recovery ideas. These are proposals to confirm with the guide, not measured facts.
RECOVERY = {
    "healthy": "none",
    "insufficient_cpu": "add_capacity_or_resize_with_approval",
    "insufficient_memory": "add_capacity_or_resize_with_approval",
    "exceeds_cluster_capacity": "flag_unrecoverable",
    "node_selector_mismatch": "suggest_label_or_selector_fix_with_approval",
    "untolerated_taint": "suggest_toleration_or_taint_removal_with_approval",
    "gang_min_available": "add_capacity_or_reduce_gang_with_approval",
}

EVID_COLS = ["run_id", "scheduler", "cluster_config", "scheduled", "pod_states",
             "podgroup_phase", "podgroup_message", "pod_event_message",
             "wall_clock_to_assignment_s", "api_timestamp_latency_s",
             "run_error", "cleanup_error", "evidence_pattern"]

with EVID.open("w", newline="") as f, TRUTH.open("w", newline="") as g:
    we = csv.DictWriter(f, fieldnames=EVID_COLS)
    wt = csv.DictWriter(g, fieldnames=["run_id", "injected_cause", "expected_recovery_draft"])
    we.writeheader(); wt.writeheader()
    for r in rows:
        pattern = norm(r["podgroup_message"]) + " || " + norm(r["pod_event_message"])
        out = {c: r.get(c, "") for c in EVID_COLS if c in r}
        out.update({"scheduler": "volcano", "cluster_config": "2real+3kwok",
                    "evidence_pattern": pattern})
        we.writerow(out)
        wt.writerow({"run_id": r["run_id"], "injected_cause": r["injected_cause"],
                     "expected_recovery_draft": RECOVERY[r["injected_cause"]]})

by = collections.defaultdict(list)
for r in rows:
    by[r["injected_cause"]].append(r)
Path("results").mkdir(exist_ok=True)
with SUMMARY.open("w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["class", "runs", "podgroup_patterns", "pod_event_patterns", "combined_patterns"])
    for cls, rs in sorted(by.items()):
        pg = {norm(x["podgroup_message"]) for x in rs}
        ev = {norm(x["pod_event_message"]) for x in rs}
        both = {norm(x["podgroup_message"]) + "||" + norm(x["pod_event_message"]) for x in rs}
        w.writerow([cls, len(rs), len(pg), len(ev), len(both)])
        print(f"{cls:<26} runs={len(rs)} podgroup={len(pg)} pod_event={len(ev)} combined={len(both)}")

after = sha(SRC)
print("\nruns.csv unchanged:", before == after)
print("wrote", EVID, TRUTH, SUMMARY)
