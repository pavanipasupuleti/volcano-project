#!/usr/bin/env python3
"""Run one scenario, capture what Volcano reports, append a row to the dataset CSV.
Usage: run_scenario.py <scenario.yaml> <injected_cause> <run_id> [wait_seconds]"""
import csv, json, subprocess, sys, time, datetime
from pathlib import Path

scenario, truth, run_id = sys.argv[1], sys.argv[2], sys.argv[3]
wait_s = int(sys.argv[4]) if len(sys.argv) > 4 else 20
job = Path(scenario).stem  # job name must equal file name

def k(*a):
    return subprocess.run(["kubectl", *a], capture_output=True, text=True).stdout

def pods():
    return json.loads(k("get", "pods", "-l", f"volcano.sh/job-name={job}", "-o", "json"))["items"]

t0 = time.time()
k("apply", "-f", scenario)
expected = sum(t["replicas"] for t in
               json.loads(k("get", "job.batch.volcano.sh", job, "-o", "json"))["spec"]["tasks"])

scheduled, latency = False, None
while time.time() - t0 < wait_s:
    p = pods()
    if len(p) == expected and all(x["spec"].get("nodeName") for x in p):
        scheduled, latency = True, round(time.time() - t0, 1)
        break
    time.sleep(1)

pgs = json.loads(k("get", "podgroups", "-o", "json"))["items"]
pg = next((g for g in pgs if any(o["name"] == job for o in g["metadata"].get("ownerReferences", []))), {})
pg_msg = next((c["message"] for c in pg.get("status", {}).get("conditions", [])
               if c["type"] == "Unschedulable"), "")
pg_phase = pg.get("status", {}).get("phase", "")

cur = pods()
names = {x["metadata"]["name"] for x in cur}
states = ",".join(sorted({x["status"]["phase"] for x in cur}))
evs = [e for e in json.loads(k("get", "events", "-o", "json"))["items"]
       if e["involvedObject"]["name"] in names and e["reason"] == "FailedScheduling"]
evs.sort(key=lambda e: e["metadata"]["creationTimestamp"])
ev_msg = evs[-1]["message"] if evs else ""

Path("data/raw").mkdir(parents=True, exist_ok=True)
json.dump({"podgroup": pg, "events": evs, "pods": cur},
          open(f"data/raw/{run_id}.json", "w"), indent=1)

k("delete", "-f", scenario, "--wait=true")

row = {"run_id": run_id, "time_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
       "scheduler": "volcano", "scenario": job, "injected_cause": truth,
       "scheduled": scheduled, "schedule_latency_s": latency, "pod_states": states,
       "podgroup_phase": pg_phase, "podgroup_message": pg_msg, "pod_event_message": ev_msg}
out = Path("data/processed/runs.csv")
out.parent.mkdir(parents=True, exist_ok=True)
new = not out.exists()
with open(out, "a", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(row))
    if new:
        w.writeheader()
    w.writerow(row)
print(json.dumps(row, indent=2))
