#!/usr/bin/env python3
"""Rule-based diagnoser for Volcano scheduling failures.

It reads ONLY these evidence columns: scheduled, pod_states, podgroup_phase,
podgroup_message, pod_event_message (+ run_error as an 'error' signal).
It never reads injected_cause, scenario or run_id. Rules come from v1 messages and the
setup-noise findings; they are frozen once tagged `diagnoser-frozen`.

Setup noise (pods target the KWOK nodes with type=kwok):
  - the 2 real Kind nodes may report 'didn't match node affinity/selector'
  - the control-plane node may report one 'untolerated taint'
So a selector mismatch is real only if it covers ALL nodes, and a taint is real only
if more than one node reports it.
"""
import argparse
import csv
import re
import sys

EVIDENCE_COLS = ["scheduled", "pod_states", "podgroup_phase", "podgroup_message",
                 "pod_event_message", "run_error"]
PRIORITY = ["insufficient_cpu", "insufficient_memory", "node_selector_mismatch", "untolerated_taint"]


def parse_event(msg):
    """'0/5 nodes are unavailable: 3 Insufficient cpu, 2 node(s) didn't match ...' -> (N, {cause: count})"""
    m = re.search(r"0/(\d+) nodes are (?:unavailable|available):\s*(.*)", msg or "")
    if not m:
        return None, {}
    n, body = int(m.group(1)), m.group(2)
    counts = {}
    for part in re.split(r",\s*", body.rstrip(". ")):
        pm = re.match(r"(\d+)\s+(.*)", part.strip())
        if not pm:
            continue
        k, text = int(pm.group(1)), pm.group(2).lower()
        if "insufficient cpu" in text:
            counts["insufficient_cpu"] = counts.get("insufficient_cpu", 0) + k
        elif "insufficient memory" in text:
            counts["insufficient_memory"] = counts.get("insufficient_memory", 0) + k
        elif "node affinity/selector" in text or "node selector" in text:
            counts["node_selector_mismatch"] = counts.get("node_selector_mismatch", 0) + k
        elif "untolerated taint" in text or "had taint" in text:
            counts["untolerated_taint"] = counts.get("untolerated_taint", 0) + k
    return n, counts


def min_available(pg_msg):
    m = re.search(r"(\d+)\s+minAvailable", pg_msg or "")
    return int(m.group(1)) if m else None


def diagnose(row):
    """Returns dict(primary=..., causes=[...], reason=...). Uses evidence columns only."""
    g = lambda k: (row.get(k) or "").strip()
    if g("run_error"):
        return dict(primary="error", causes=[], reason="run_error present")
    if g("scheduled").lower() == "true":
        return dict(primary="healthy", causes=[], reason="scheduled")
    pg_msg, ev_msg, phase = g("podgroup_message"), g("pod_event_message"), g("podgroup_phase")
    if not pg_msg and not ev_msg:
        if phase == "Pending" and not g("pod_states"):
            return dict(primary="exceeds_cluster_capacity", causes=["exceeds_cluster_capacity"],
                        reason="PodGroup never admitted: no pods, no message")
        return dict(primary="unknown", causes=[], reason="no evidence")

    n, counts = parse_event(ev_msg or pg_msg)
    real = {}
    for c, k in counts.items():
        if c == "node_selector_mismatch" and n and k < n:
            continue  # only some nodes (the real Kind nodes) -> setup noise
        if c == "untolerated_taint" and k <= 1:
            continue  # single control-plane taint -> setup noise
        real[c] = k
    causes = sorted(real, key=lambda c: (-real[c], PRIORITY.index(c)))

    ma = min_available(pg_msg)
    if ma and ma > 1:
        return dict(primary="gang_min_available", causes=["gang_min_available"] + causes,
                    reason=f"minAvailable={ma} not reachable")
    if causes:
        return dict(primary=causes[0], causes=causes, reason="event reasons: " + str(real))
    return dict(primary="unknown", causes=[], reason="message not recognised")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    a = ap.parse_args()
    rows = list(csv.DictReader(open(a.input)))
    with open(a.output, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["run_id", "diagnosed_primary", "diagnosed_causes", "reason"])
        for r in rows:
            d = diagnose({k: r.get(k, "") for k in EVIDENCE_COLS})  # allowlist: no answer key
            w.writerow([r["run_id"], d["primary"], "|".join(d["causes"]), d["reason"]])
    print(f"wrote {len(rows)} diagnoses -> {a.output}")


if __name__ == "__main__":
    main()
