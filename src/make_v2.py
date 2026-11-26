#!/usr/bin/env python3
"""Generate the Dataset v2 scenario files, truth file and run plan.
Needs no cluster. Writes only under data/v2/ and refuses to overwrite."""
import csv
import random
import stat
from pathlib import Path

OUT = Path("data/v2")
SCEN = Path("scenarios/v2")
RUNS_PER_CLASS = 15
SEED = 2026

if OUT.exists() and any(OUT.iterdir()):
    raise SystemExit(f"{OUT} already exists and is not empty. No changes made; inspect it first.")

S = []


def add(cls, name, causes, pods, cpu, mem=None, sel=None, taint=None):
    S.append(dict(cls=cls, name=name, causes=causes, pods=pods, cpu=cpu,
                  mem=mem, sel=sel, taint=taint))


add("healthy", "v2-healthy-1pod-500m", [], 1, "500m")
add("healthy", "v2-healthy-2pod-1cpu", [], 2, "1")
add("healthy", "v2-healthy-4pod-2cpu", [], 4, "2")
for c in (5, 8, 12, 16):
    add("insufficient_cpu", f"v2-cpu-{c}", ["insufficient_cpu"], 1, str(c))
for g in (9, 12, 20, 30):
    add("insufficient_memory", f"v2-mem-{g}gi", ["insufficient_memory"], 1, "100m", mem=g)
for g in (40, 48, 64, 128):
    add("exceeds_cluster_capacity", f"v2-capacity-{g}gi", ["exceeds_cluster_capacity"], 1, "100m", mem=g)
for k, v in (("disktype", "nvme"), ("gpu", "a100"), ("zone", "far-away")):
    add("node_selector_mismatch", f"v2-selector-{k}", ["node_selector_mismatch"], 1, "1", sel=(k, v))
for name, key, val in (("fault", "injected/fault", "true"),
                       ("maintenance", "injected/maintenance", "true"),
                       ("dedicated", "injected/dedicated", "batch")):
    add("untolerated_taint", f"v2-taint-{name}", ["untolerated_taint"], 1, "1", taint=(key, val))
for pods, cpu in ((4, "3"), (8, "2"), (16, "1")):
    add("gang_min_available", f"v2-gang-{pods}x{cpu}cpu", ["gang_min_available"], pods, cpu)
add("mixed_cause", "v2-mixed-cpu-selector", ["insufficient_cpu", "node_selector_mismatch"],
    1, "16", sel=("disktype", "ssd"))
add("mixed_cause", "v2-mixed-mem-taint", ["insufficient_memory", "untolerated_taint"],
    1, "100m", mem=12, taint=("injected/fault", "true"))
add("mixed_cause", "v2-mixed-selector-taint", ["node_selector_mismatch", "untolerated_taint"],
    1, "1", sel=("zone", "far-away"), taint=("injected/maintenance", "true"))

# Draft ideas to confirm with the guide; not measured facts.
RECOVERY = {
    "healthy": "none",
    "insufficient_cpu": "add_capacity_or_resize_with_approval",
    "insufficient_memory": "add_capacity_or_resize_with_approval",
    "exceeds_cluster_capacity": "flag_unrecoverable",
    "node_selector_mismatch": "suggest_label_or_selector_fix_with_approval",
    "untolerated_taint": "suggest_toleration_or_taint_removal_with_approval",
    "gang_min_available": "add_capacity_or_reduce_gang_with_approval",
    "mixed_cause": "fix_visible_cause_then_recheck_with_approval",
}


def manifest(s):
    sel = f"{s['sel'][0]}: {s['sel'][1]}" if s["sel"] else "type: kwok"
    res = [f'              cpu: "{s["cpu"]}"']
    if s["mem"]:
        res.append(f'              memory: "{s["mem"]}Gi"')
    requests = "\n".join(res)
    return f"""apiVersion: batch.volcano.sh/v1alpha1
kind: Job
metadata:
  name: {s['name']}
spec:
  schedulerName: volcano
  minAvailable: {s['pods']}
  tasks:
  - name: worker
    replicas: {s['pods']}
    template:
      spec:
        restartPolicy: Never
        nodeSelector:
          {sel}
        tolerations:
        - key: kwok.x-k8s.io/node
          operator: Equal
          value: fake
          effect: NoSchedule
        containers:
        - name: pause
          image: registry.k8s.io/pause:3.10
          resources:
            requests:
{requests}
"""


def setup_sh(key, val):
    return f"""#!/usr/bin/env bash
set -euo pipefail
kubectl taint nodes --all {key}={val}:NoSchedule --overwrite
"""


def teardown_sh(key):
    return f"""#!/usr/bin/env bash
set -euo pipefail
# Remove only this injected taint; running it twice is harmless.
nodes=$(kubectl get nodes -o 'jsonpath={{range .items[*]}}{{.metadata.name}}{{" "}}{{range .spec.taints[?(@.key=="{key}")]}}{{.key}}{{end}}{{"\\n"}}{{end}}')
while read -r node taint; do
  if [[ "$taint" == "{key}" ]]; then
    kubectl taint node "$node" {key}-
  fi
done <<< "$nodes"
"""


SCEN.mkdir(parents=True)
catalog, truth = [], []
for s in S:
    (SCEN / f"{s['name']}.yaml").write_text(manifest(s))
    setup = teardown = ""
    if s["taint"]:
        key, val = s["taint"]
        setup, teardown = f"{s['name']}.setup.sh", f"{s['name']}.teardown.sh"
        for fname, body in ((setup, setup_sh(key, val)), (teardown, teardown_sh(key))):
            p = SCEN / fname
            p.write_text(body)
            p.chmod(p.stat().st_mode | stat.S_IXUSR)
    sel = f"{s['sel'][0]}={s['sel'][1]}" if s["sel"] else ""
    taint = f"{s['taint'][0]}={s['taint'][1]}" if s["taint"] else ""
    desc = (f"{s['cls']}: pods={s['pods']} cpu={s['cpu']} mem={s['mem'] or '-'}Gi "
            f"selector={sel or '-'} taint={taint or '-'}")
    catalog.append([s["name"], s["cls"], setup, teardown, desc])
    causes = s["causes"] + ["", ""]
    truth.append([s["name"], s["cls"], causes[0], causes[1], s["pods"], s["cpu"],
                  s["mem"] or "", sel, taint, RECOVERY[s["cls"]]])

with (OUT / "v2_catalog.csv").open("w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["scenario", "injected_cause", "setup_script", "teardown_script", "description"])
    w.writerows(catalog)

with (OUT / "v2_truth.csv").open("w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["scenario", "class", "cause_1", "cause_2", "pods", "cpu", "memory_gib",
                "selector", "taint", "expected_recovery_draft"])
    w.writerows(truth)

by_cls = {}
for s in S:
    by_cls.setdefault(s["cls"], []).append(s)
plan, counter = [], {}
for cls, items in by_cls.items():
    for i in range(RUNS_PER_CLASS):
        s = items[i % len(items)]
        counter[s["name"]] = counter.get(s["name"], 0) + 1
        plan.append((s["name"], f"{s['name']}-r{counter[s['name']]}"))
random.Random(SEED).shuffle(plan)

with (OUT / "v2_plan.csv").open("w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["order", "run_id", "scenario"])
    for i, (scenario, run_id) in enumerate(plan, 1):
        w.writerow([i, run_id, scenario])

print(f"{len(S)} scenarios, {len(plan)} planned runs, written under {OUT}/")
for cls, items in by_cls.items():
    print(f"  {cls:<26} settings={len(items)} runs={RUNS_PER_CLASS}")
