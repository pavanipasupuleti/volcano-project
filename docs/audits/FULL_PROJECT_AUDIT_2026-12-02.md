# Full Project Audit — "A Volcano-Based Framework for Detection and Recovery of Kubernetes Scheduling Problems"

Audit date: 2026-12-02 · Branch: `codex/recovery-planner` @ `82955a9` · Auditor: Claude (code-level, evidence-based)

**How this audit was done.** Every source file in `src/`, `scripts/`, `tests/`, `dashboard*/`, `deploy/`, `scenarios/` and the shell
entry points was read in full. The 103 unit tests were executed. Every reported detection metric was **recomputed from the saved
data** into a scratch folder and compared byte-for-byte with `results/`. Git history was used to verify the "frozen diagnoser" claim.
**No cluster operation was performed** (no `kubectl apply/delete/taint`), so live behaviour is reported from saved evidence only.

Legend used throughout: **VERIFIED** = I executed it and saw the result · **CODE-VERIFIED** = read the code, logic is correct, not executed
· **FROM SAVED EVIDENCE** = relies on files produced earlier on your cluster · **NOT EXECUTED** · **NOT IMPLEMENTED**.

---

## Executive summary (read this first)

| Question | Honest answer |
|---|---|
| Does the project genuinely use Volcano? | **Yes.** Workloads are real `batch.volcano.sh/v1alpha1` Jobs with `schedulerName: volcano`, `minAvailable` (gang), and the evidence comes from real Volcano **PodGroups** and events. Not just mentioned in docs. |
| Is detection implemented? | **Yes, but simple**: "not all pods bound within the wait window" (`run_scenario.py:65-100`). |
| Is root-cause diagnosis implemented? | **Yes** — a rule-based message parser (`src/diagnoser.py`) — for 6 causes. **Affinity/anti-affinity is not covered.** |
| Is the diagnosis result trustworthy? | **Mostly yes.** The diagnoser was frozen *before* the v2 test data was collected (git-verified). Results reproduce exactly. |
| Is automated recovery implemented? | **Partially.** A careful planner + three live demo scripts exist (CPU via adding a node, taint removal, CPU+taint). **They are NOT connected to the detector/diagnoser** — each script hardcodes which fault it injects and which fix it applies. There is no closed loop "detect → diagnose → choose action → recover". |
| Are recovery metrics meaningful? | Partly. 15/15 trials succeeded, but the scenarios are built so that the fix works; n=5 per scenario; timings include deliberate `sleep`s. |
| Is scheduling latency measured correctly? | **No.** Kubernetes timestamps have 1-second resolution: **all 10 scheduled v2 runs report exactly 1.0 s**. The metric carries no information. |
| Is the baseline comparison fair? | **Partly.** Message-baseline vs diagnoser is fair. The "default scheduler" comparison is *not* a scheduler comparison; its 0% on selector runs is caused by a **diagnoser bug**, not by the default scheduler. |
| Overall status | **Partially Complete** (≈64% by the checklist in §D4.3). Detection + diagnosis are research-grade; recovery and evaluation need the work in Deliverable 5. |

---

# DELIVERABLE 1 — Complete folder and file explanation

## D1.1 Directory tree (644 tracked files)

```
volcano-project/
├── Makefile                     entry point: make / demo / test / evaluate / check / step targets / dashboard
├── README.md                    project overview (contains stale + one false claim, see D3)
├── PROJECT_REVIEW_GUIDE.md      earlier review guide (hardcoded-value table, Mermaid diagram)
├── .gitignore                   ignores .venv/, outputs/, data/external/, organized/, caches
├── .pod/settings.local.json     local tool settings (untracked, ignored) — not part of project
├── .venv/                       Python 3.12.10 env (PyYAML, openpyxl, pandas, streamlit) — untracked
├── paper/                       EMPTY folder
│
├── src/                         ── ALL CORE CODE (27 modules, ~3,300 lines) ──
│   ├── config.py                paths, scheduler name, timeouts, CSV schema, scenario catalog loader
│   ├── kube.py                  kubectl subprocess wrapper (+ KubectlError)
│   │   ── Experiment runners ──
│   ├── run_scenario.py          run ONE Volcano scenario: apply → wait → collect evidence → delete → save
│   ├── run_batch.py             run every v1 scenario N rounds (+ setup/teardown scripts)
│   ├── run_v2.py                run the v2 plan (120 runs) by re-pointing run_scenario at scenarios/v2
│   ├── run_default.py           run v2 scenarios as plain Pods on the DEFAULT kube-scheduler (69 runs)
│   │   ── Dataset construction ──
│   ├── make_v2.py               generate the 27 v2 scenario YAMLs, truth file, shuffled plan (one-shot)
│   ├── v2_gate.py               pre-run design check: does each injected cause really hold? (one-shot)
│   ├── enrich_v1.py             split v1 runs.csv into evidence / truth files (one-shot, hardcoded 210)
│   ├── preprocess_dataset.py    validate runs.csv vs raw JSON; drop stale events (pod-UID filter)
│   ├── build_dataset.py         build the packaged dataset/ folder (runs/messages/labels/scenarios)
│   ├── build_workbook.py        build dataset/volcano_datasets.xlsx (results sheet is HARDCODED)
│   ├── extract_pod_scheduling.py  extract 12 "Pod Scheduling" defects from an external Figshare dataset
│   │   ── Detection / diagnosis / scoring ──
│   ├── baseline_detector.py     BASELINE: keyword match on the message text
│   ├── diagnoser.py             PROPOSED: rule-based diagnoser (frozen 2026-11-04)
│   ├── score_diagnoser.py       scoring: any-correct / all-correct, confusion matrix, P/R
│   │   ── Recovery (planner + safety checks) ──
│   ├── recovery_policy.py       load/validate deploy/recovery-policy.json (allowlist + limits)
│   ├── collect_recovery_evidence.py  read-only snapshot of nodes, pods, job
│   ├── resource_quantities.py   exact K8s quantity parser ("500m", "8Gi", "1e3")
│   ├── resource_accounting.py   per-pod effective request, per-node allocatable/requested/available
│   ├── node_eligibility.py      per-node feasibility: selector, taints, readiness, CPU, memory, slots
│   ├── group_placement.py       bounded backtracking search: can a group of pods all be placed?
│   ├── volcano_job_adapter.py   map Volcano Job tasks/replicas to observed pods
│   ├── analyze_recovery_job.py  combines the above: all-remaining + minAvailable-group feasibility
│   ├── recovery_candidates.py   build a hypothetical KWOK node definition (validated)
│   ├── simulate_recovery.py     "what if we add these nodes?" — offline re-analysis
│   └── plan_node_additions.py   search 1..N added nodes until the job becomes feasible (plan only)
│
├── scripts/
│   ├── project.sh               implementation of make all/demo/test/evaluate/check
│   ├── steps.sh                 implementation of make prepare/run/validate/baseline/diagnose/score
│   ├── live_cpu_recovery.py     LIVE demo: 16-CPU job blocked → plan → create KWOK node → verify scheduled
│   ├── live_taint_recovery.py   LIVE demo: tainted node → remove owned taint → verify scheduled
│   ├── live_mixed_recovery.py   LIVE demo: CPU+taint → add node (still blocked) → remove taint → verified
│   └── evaluate_recovery.py     repeat the 3 demos (4 extra trials each) and aggregate
│
├── tests/                       12 files, 103 tests (all pass) — see D3.9 for coverage gaps
├── scenarios/
│   ├── v1/                      7 Volcano Job YAMLs + scenario_catalog.csv + taint setup/teardown
│   └── v2/                      27 generated YAMLs + 5 taint setup/teardown pairs
├── deploy/
│   ├── kind-volcano.yaml        kind cluster: 1 control-plane + 1 worker, K8s v1.34.11 (digest-pinned)
│   ├── kwok-nodes.yaml          3 fake KWOK nodes, 4 CPU / 8Gi / 110 pods each, label type=kwok
│   ├── kwok-node-initialize.json  customised KWOK Stage (hostname-only addresses)
│   └── recovery-policy.json     recovery allowlist, limits, removable taints
├── data/
│   ├── raw/                     210 raw JSON (v1) + 1 rerun file
│   ├── processed/               runs.csv (v1, 210 rows), v1_evidence.csv, v1_truth.csv, run_events.csv,
│   │                            node_capacity_snapshot.json
│   ├── v2/                      v2_runs.csv (120), v2_truth/catalog/plan, raw/ (120), default_runs.csv (69),
│   │                            default_raw/ (69), v2_infra_failures.csv + raw_infra_failures/ (2)
│   └── live/                    live_runs.csv + raw/ (dashboard demo runs; not scored)
├── dataset/                     packaged dataset (runs/messages/labels/scenarios.csv, xlsx, docs)
├── results/                     baseline_confusion, v1/v2/default diag CSVs, recovery/*.json
├── docs/                        PROJECT_COMPLETE_GUIDE.md, recovery-policy.md, kwok-networking.md,
│                                audits/ (review_report, v2_label_audit), design/, integrity/ (sha256)
├── examples/                    early learning manifests (default-scheduler, gang, KWOK)
├── logs/                        development/ (step2–step8 transcripts), batch_runs/, external_data/
├── review/                      DEMO_RUNBOOK.md, FILE_INVENTORY.md, demo.sh, cleanup notes
├── dashboard/                   OLD Streamlit dashboard (stale: says diagnoser "Not built yet")
├── dashboard_prototype/         CURRENT Streamlit dashboard (used by `make dashboard`)
├── archive/                     superseded runner, prototype data, old backups (kept for provenance)
└── outputs/                     (gitignored, 13 MB) every make/live run + RECOVERY EVIDENCE
```

## D1.2 Folder purposes and how they connect

```
scenarios/*.yaml ──► run_scenario / run_batch / run_v2 / run_default ──► data/**/raw/*.json + *runs.csv
                                                                              │
                     preprocess_dataset (validate) ◄──────────────────────────┤
                     enrich_v1 / build_dataset / build_workbook ──► dataset/  │
                                                                              ▼
                     baseline_detector ─┐                         diagnoser ─► results/*_diag.csv
                                        └──► score_diagnoser ◄──── *_truth.csv (answer key)
deploy/recovery-policy.json ─► recovery_policy ─► recovery planner modules ─► scripts/live_*_recovery.py
                                                                              └► outputs/ + results/recovery/
```

**Important observation:** the left half (detection/diagnosis) and the right half (recovery) **share no code path**. `diagnoser.py` is
never imported by any recovery module, and no recovery module reads `*_diag.csv`.

## D1.3 File-by-file explanation of the important files

For each: purpose · key functions · input → output · depends on / used by · correctness verdict.

### `src/config.py` (83 lines)
- **Purpose:** single place for paths (`PROJECT_ROOT`, `SCENARIOS_DIR`, `RUNS_CSV`…), `SCHEDULER_NAME="volcano"`, timeouts
  (`DEFAULT_WAIT_SECONDS=20`, `KUBECTL_TIMEOUT_SECONDS=30`, `CLEANUP_TIMEOUT_SECONDS=45`, `POLL_INTERVAL_SECONDS=1`), the 14-column
  `RUN_FIELDS` schema, and the `Scenario` dataclass + `load_catalog()`.
- **Used by:** run_scenario, run_batch, run_v2, baseline_detector, preprocess_dataset, kube, recovery_policy, dashboards.
- **Verdict:** Correct. Note: `SCENARIOS_DIR` is a module global that `run_v2.py` monkey-patches at runtime (works, but fragile).
  `SCHEDULER_NAME` is only written into the CSV — the *actual* scheduler is decided by `schedulerName:` inside each YAML.

### `src/kube.py` (42 lines)
- `kubectl(*args)` runs kubectl with timeout and raises `KubectlError`; `kubectl_json` parses `-o json`; `list_pods_of_job` selects pods by
  label `volcano.sh/job-name`. Uses the **current kubectl context** (no `--context`) — the shell entry points check the context first.
- **Verdict:** Correct and minimal.

### `src/run_scenario.py` (335 lines) — the experiment engine
- **Flow:** `validate_run` (refuses duplicate run ids / wrong CSV header) → `apply_and_wait` (deletes leftovers, starts timer, `kubectl apply`,
  polls every 1 s until all expected pods have `spec.nodeName` or the deadline) → `collect_evidence` (Job, pods, **PodGroup matched by
  owner UID**, FailedScheduling events filtered by **pod UID**) → `pod_scheduling_latencies` → `cleanup` → write raw JSON + CSV row.
- **Input:** scenario name (catalog). **Output:** `data/raw/<run_id>.json`, one row in `runs.csv`.
- **Verdict:** Well engineered (UID matching fixed the earlier stale-event bug; errors are recorded, not hidden).
  Issues: latency resolution (D3, issue 5); only the **last** event message is kept (`build_row`, line 230); `main()` delegates to
  `run_batch.run_one` (circular-looking import, works because it is imported inside the function).

### `src/run_batch.py` (106 lines)
- Runs setup script → `run_scenario` → teardown. **Stops the whole batch if teardown/cleanup fails** (prevents contaminated runs). Correct.

### `src/run_v2.py` (83 lines)
- Re-points the runner at `scenarios/v2`, runs `v2_plan.csv`, skips finished run ids (restartable). Refuses to write to v1 runs.csv.
- **Issue:** teardown failure only prints a WARNING (lines 73-78), unlike v1 which stops — a failed taint removal could contaminate
  the next run. (In the saved data, cleanup_error is empty for all 120 runs, so the recorded data is not affected.)

### `src/run_default.py` (142 lines)
- Converts each v2 Volcano Job into plain Pods **without** `schedulerName` → default kube-scheduler. Skips gang class and the infeasible
  healthy-4pod scenario. 3 runs per scenario → 69 runs. Uses PyYAML.
- **Issue:** observation window differs from the Volcano runs (stops 10 s after the first `PodScheduled=False`, max 40 s; Volcano waits the full
  45 s). It does not record latency. Fine for *message* comparison, not for *timing* comparison.

### `src/make_v2.py` / `src/v2_gate.py` / `src/enrich_v1.py` (one-shot generators)
- `make_v2.py`: defines 27 scenarios over 8 classes, writes YAMLs, setup/teardown scripts, truth, and a seeded (2026) shuffled plan of
  15 runs/class. `v2_gate.py`: checks each injected cause *holds* and no extra cause holds, against `node_capacity_snapshot.json`.
  `enrich_v1.py`: splits v1 into evidence/truth (the answer key is kept apart from evidence — good practice).
- **Verdict:** Correct by design; all refuse to overwrite (good for provenance). The gate missed per-node system overhead (100m CPU), which
  made `v2-healthy-4pod-2cpu` infeasible — **you found and documented this yourself** in `docs/audits/v2_label_audit.md`. Good.
- All use **cwd-relative paths** (`Path("data/v2")`) → must be run from the project root.

### `src/preprocess_dataset.py` (112 lines)
- Validates that every CSV row equals the `run` record inside its raw JSON, and writes clean events (pod-UID filtered).
- **VERIFIED:** 210 runs, 0 problems, 540 clean events, 8,730 stale events dropped from 150 runs.

### `src/baseline_detector.py` (122 lines) — BASELINE
- `predict(row)`: healthy if scheduled; else take the text after "Origin reason is" and return the first of 4 keywords
  (Insufficient cpu / memory / untolerated taint / node affinity/selector); else `unknown`. Includes `per_class_metrics` (P/R/F1).
- **Verdict:** Correct and a fair "naive" baseline. Hard-wired to v1 classes (`config.load_catalog()`), so it can only score v1-style data.

### `src/diagnoser.py` (102 lines) — PROPOSED DIAGNOSER (core contribution)
- Reads **only** evidence columns (allow-list `EVIDENCE_COLS`; the answer key is never passed in — line 96).
- Algorithm in D2.4. **Verdict:** logic matches its documentation, results reproduce; has 3 real weaknesses (D3 issues 1-4). **Zero unit tests.**

### `src/score_diagnoser.py` (58 lines)
- Any-correct (diagnosis names ≥1 true cause), all-correct (names all), confusion on primary, per-class P/R.
- **Issues:** module-level script (no `main()`, cannot be imported/tested); per-class precision for single-cause classes is lowered by mixed-cause
  rows (e.g. `insufficient_cpu` precision 0.75 only because 5 mixed runs were diagnosed as CPU — which is *partly correct*); prints `nan`.

### `src/build_dataset.py` / `src/build_workbook.py`
- `build_dataset.py` correctly joins v1/v2/default with labels and refuses on any missing label/duplicate.
- `build_workbook.py` **hardcodes the results table** (lines 120-129: "71.4%", "96%", "65%"…). I verified the numbers are currently correct,
  but they will silently go stale if data changes. Compute them instead.

### `src/extract_pod_scheduling.py`
- Filters 12 "Pod Scheduling" records out of 719 in an external Helm-chart defect dataset (Figshare). Input is in `data/external/` which is
  **gitignored** → not reproducible from the repository. Used only as **motivation**; not connected to detection.

### Recovery modules (`src/recovery_*.py`, `resource_*.py`, `node_eligibility.py`, `group_placement.py`, `volcano_job_adapter.py`, `analyze_recovery_job.py`, `simulate_recovery.py`, `plan_node_additions.py`)
- **What they do together:** given a read-only cluster snapshot and a Volcano Job, compute exact pod requests (incl. init containers and
  pod overhead), per-node free capacity, check each pending replica against each node (selector, taints/tolerations, readiness, cordon,
  CPU, memory, pod slots), search for a placement of all remaining replicas and of a `minAvailable`-sized group, and — if infeasible — propose
  1..3 new KWOK nodes (with labels/taints from an allow-list and measured daemon overhead), re-simulating until feasible.
- **Verdict (CODE-VERIFIED + 70+ tests pass):** This is the most carefully engineered part of the project (exact fractions, UID/resourceVersion
  preconditions, budgets, explicit "unknown" instead of guessing). Limits: unsupported features raise `ValueError` instead of being
  modelled — **`affinity`, topologySpread, hostPorts, PVC volumes, runtimeClass** (`node_eligibility.py:28-59`). Not a scheduler replica;
  it does not model Volcano queues/proportion/enqueue.
- `recovery_policy.validate_policy` requires the JSON to match fixed values *exactly* (`fixed`, `EXPECTED_LABELS`, `EXPECTED_TAINTS`), so the
  "configuration file" cannot actually be changed — it is a checksum, not configuration.
- `mode: "plan_only"` in the policy is validated but the live scripts then mutate the cluster anyway — the policy `mode` is not enforced
  by the executors.

### `scripts/live_*_recovery.py` and `scripts/evaluate_recovery.py`
- Each script: create an isolated namespace + KWOK node(s) with ownership labels → create a deliberately blocked Volcano Job → confirm it stays
  Pending for 10 s → analyse/plan → apply ONE action guarded by UID/resourceVersion JSON-patch `test` ops → wait ≤30 s for assignment →
  delete only owned resources → save evidence. Default is **review mode**; `--execute` is required to touch the cluster. Very safe design.
- **But:** the fault and the action are fixed in code (16 CPU job → add node; `injected/fault` taint → remove it). The diagnoser is never called.
  `live_taint_recovery.py` does not use the planner at all — it hardcodes the action and only uses `analyze_job` to confirm.
- `evaluate_recovery.py` re-verifies first-run evidence by SHA-256 from `outputs/…` — **which is gitignored**, so the evaluation cannot be
  re-verified on a fresh clone.

### Shell / entry points
- `Makefile` → `scripts/project.sh` (all/demo/test/evaluate/check) and `scripts/steps.sh` (step-by-step). Good: context check, lock dirs,
  per-run output folders, transcript logs. `review/demo.sh` hardcodes `/Users/pavanipasupuleti/volcano-project` and `/private/tmp`.

### Dashboards
- `dashboard_prototype/` (current, `make dashboard`): reads saved data and runs the real baseline + diagnoser; live mode calls the real runners.
  Docstring line 3-4 says "**Recovery is not implemented in the project**" — now stale.
- `dashboard/` (old): says "Rule-based diagnoser — Not built yet" (`dashboard/app.py:170`) — stale; should be archived or labelled.

## D1.4 Unused / duplicate / temporary / unnecessary files

| File(s) | Category | Recommendation (I deleted nothing) |
|---|---|---|
| `dashboard/` (whole folder) | Superseded by `dashboard_prototype/`, contains false statements | Move to `archive/` or add a banner |
| `archive/1_Live_demo_before_new_runner.py.txt` | Near-duplicate of `dashboard/pages/1_Live_demo.py` (1-line diff) | Keep in archive only |
| `paper/` | Empty folder | Fill or remove |
| `.pod/settings.local.json` | Local tool config (already untracked) | Ignore |
| `scripts/__pycache__`, `.DS_Store` | Caches | Already ignored |
| `outputs/` (13 MB) | Run outputs — **but contains the only copy of recovery evidence** | Copy the 15 verified recovery evidence folders into tracked `results/recovery/evidence/` |
| `src/enrich_v1.py`, `make_v2.py`, `extract_pod_scheduling.py`, `build_workbook.py` | One-shot provenance scripts that refuse to re-run | Keep; move to `src/oneshot/` or document as such |

## D1.5 Missing files/components

1. `requirements.txt` (PyYAML, openpyxl, pandas, streamlit are used; README claims "standard library only").
2. Volcano installation script/values with a **pinned version** (only a Helm transcript exists in `logs/development/step3_install.log`; no version recorded).
3. KWOK installation script with pinned version.
4. Volcano scheduler configuration (`volcano-scheduler.conf`: actions/plugins) and any Queue manifests — the project uses the default queue/config implicitly.
5. A closed-loop recovery orchestrator (detect → diagnose → act → verify).
6. Tests for `diagnoser.py`, `score_diagnoser.py`, `plan_node_additions.py`.
7. Affinity / anti-affinity scenarios.
8. A metrics script that computes everything in one place (binary detection accuracy, macro-F1, recovery success, timings) and writes a table.

---

# DELIVERABLE 2 — End-to-end architecture and execution workflow

## D2.1 Concepts in plain language (grounded in this project)

- **Kubernetes** runs containers on a group of machines. A **cluster** = machines (**nodes**) + a control plane that decides what runs where.
  Your cluster: `kind` (Kubernetes-in-Docker) v1.34.11 with 1 control-plane + 1 real worker, plus **3 KWOK fake nodes** (4 CPU / 8 GiB each).
  KWOK nodes are API objects only — pods "run" on them in simulation — so you can test big requests on a laptop.
- A **pod** is the smallest unit that runs; it **requests** resources (`cpu: "16"`, `memory: "12Gi"`). A **workload** is something that creates
  pods — here, Volcano **Jobs**.
- The **scheduler** picks a node for each pending pod. It **filters** nodes (enough free CPU/memory? labels match the `nodeSelector`? taints
  tolerated?) then **scores** the survivors. If no node passes, the pod stays **Pending** and an event `FailedScheduling` is written, e.g.
  `0/5 nodes are unavailable: 5 Insufficient cpu.`
- **Taints/tolerations:** a node with a taint repels pods unless the pod has a matching toleration. Your KWOK nodes carry
  `kwok.x-k8s.io/node=fake:NoSchedule`, and every scenario tolerates it; injected faults add e.g. `injected/fault=true:NoSchedule`.
- **Node selector / affinity:** a pod may demand node labels (`disktype: ssd`). If no node has it → unschedulable.
- **Volcano** is a batch scheduler for AI/ML/HPC. Key idea: **gang scheduling** — a Job with `minAvailable: 8` gets either ≥8 pods placed
  together or none. The default scheduler places pods one by one, so a distributed training job can end up half-started, holding resources
  and deadlocking. Volcano groups the pods in a **PodGroup**, admits it via a **Queue** ("enqueue" action), and only binds when the gang fits.
- **Detection** = noticing a workload is stuck. **Root-cause diagnosis** = saying *why* (CPU? selector?). **Recovery** = changing something so
  the scheduler can succeed (add capacity, remove a wrong taint) and confirming the pods are then placed (**rescheduling** is done by Volcano itself
  once the obstacle is gone).

## D2.2 Why scheduling failures occur (as reproduced in your scenarios)

| Cause | Your scenario | What Volcano shows |
|---|---|---|
| Insufficient CPU | `cpu-shortage-01`: 16 CPU on 4-CPU nodes | event `0/5 nodes are unavailable: 5 Insufficient cpu.` |
| Insufficient memory | `memory-shortage-01`: 12 Gi on 8 Gi nodes | `... Insufficient memory` |
| Exceeds cluster capacity | `cluster-capacity-01`: 64 Gi > total cluster memory | **No pods created, no message, PodGroup Pending** (Volcano's enqueue never admits it) |
| Node selector mismatch | `selector-mismatch-01`: `disktype=ssd` absent | `node(s) didn't match Pod's node affinity/selector` |
| Untolerated taint | `taint-01`: all nodes tainted by setup script | `node(s) had untolerated taint` |
| Gang unsatisfiable | `gang-unsat-01`: 8 × 3 CPU, minAvailable 8 | PodGroup: `... 8 minAvailable ...`, pods "can possibly be assigned … once minAvailable is satisfied" |

## D2.3 Complete execution pipeline (with the exact file for each stage)

```
 INPUT                scenarios/v1/scenario_catalog.csv + scenarios/v1/*.yaml (v2: data/v2/v2_plan.csv + scenarios/v2/*)
   │
 WORKLOAD CREATION    src/run_batch.py → setup script (taint) → src/run_scenario.py::apply_and_wait  (kubectl apply Volcano Job)
   │
 SCHEDULING           Volcano controller creates PodGroup + pods → volcano-scheduler (enqueue/allocate) — external, in cluster
   │
 MONITORING           src/run_scenario.py::apply_and_wait  (poll pods every 1 s for spec.nodeName, up to --wait seconds)
   │
 FAILURE DETECTION    same function: scheduled = all expected pods bound before deadline        → runs.csv: scheduled
   │
 EVIDENCE CAPTURE     src/run_scenario.py::collect_evidence (Job, pods, PodGroup by owner UID, FailedScheduling events by pod UID)
   │                  → data/raw/<run>.json + runs.csv row; validated by src/preprocess_dataset.py
 ROOT-CAUSE DIAGNOSIS src/diagnoser.py (proposed) and src/baseline_detector.py (baseline)            → results/*_diag.csv
   │
 SCORING              src/score_diagnoser.py vs *_truth.csv                                           → printed tables
   ┆
   ┆  ✂ ── NO CONNECTION HERE (the pipeline above ends; the one below is started by hand) ──
   ┆
 RECOVERY (separate)  scripts/live_{cpu,taint,mixed}_recovery.py --execute
                       ├─ src/collect_recovery_evidence.py (snapshot)
                       ├─ src/analyze_recovery_job.py (+ node_eligibility, group_placement, resource_accounting, volcano_job_adapter)
                       ├─ src/plan_node_additions.py / simulate_recovery.py / recovery_candidates.py (CPU, mixed)
                       ├─ action: kubectl create node / JSON-patch remove taint (UID-guarded)
 RESCHEDULING          Volcano re-tries automatically on its next scheduling cycle (no project code)
   │
 VERIFICATION          scripts/live_*::scheduled()  (pod bound to the expected node within 30 s)        → outputs/…/result.json
 EVALUATION            scripts/evaluate_recovery.py → results/recovery/evaluation-summary.json
```

## D2.4 Algorithms

**Detection (run_scenario.py:65-100).** `scheduled = len(pods) ≥ Σ task.replicas AND every pod has spec.nodeName` before the deadline
(20 s v1, 45 s v2). Time-out based: a slow but healthy job would be a false positive.

**Diagnosis (diagnoser.py:53-83)** — ordered rules:
1. `run_error` non-empty → `error` (infrastructure problem, not a scheduling cause).
2. `scheduled == true` → `healthy`.
3. No PodGroup message and no event: if PodGroup phase `Pending` and no pods exist → `exceeds_cluster_capacity`; else `unknown`.
4. Parse `0/N nodes are unavailable: k1 reason1, k2 reason2…` into counts per cause.
5. **Noise filter** (specific to your cluster topology): drop selector-mismatch if it covers fewer than all N nodes (the 2 real Kind nodes lack
   `type=kwok`); drop taint if only 1 node reports it (the control-plane taint).
6. If the PodGroup message says `minAvailable > 1` → primary `gang_min_available` (plus any per-node causes as secondary).
7. Else primary = cause with largest node count (tie-break CPU > memory > selector > taint). Else `unknown`.

**Baseline (baseline_detector.py:29-38).** First keyword found in the message → that cause. Cannot detect capacity (no message) or gang.

**Recovery decision.** There is no general decision function. Per script: CPU → `plan_node_additions` (try 1, 2, 3 new nodes, round-robin
packing, simulate each, take the first feasible); taint → remove the exact owned taint if simulation says that alone makes the job feasible;
mixed → add node (verify still blocked) then remove taint. Every mutation is preceded by a fresh re-check and guarded by UID/resourceVersion.

**Retry/reschedule.** The project never deletes or re-submits pods (`preserve_workload_spec: true`); it relies on Volcano re-trying. There is
**no retry/back-off policy** in the code. Infinite-loop risk: **none today** (each script performs at most 1-2 actions, waits ≤30 s, then exits);
a future closed loop must keep `max_repair_actions` and `recovery_timeout_seconds` enforced cumulatively (the policy has them; executors do not
yet track cumulative budgets, as `simulate_recovery.py:128` itself notes).

## D2.5 Module dependency diagram

```mermaid
graph LR
  config --> kube
  config --> run_scenario
  kube --> run_scenario --> run_batch
  run_scenario --> run_v2
  config --> baseline_detector
  config --> preprocess_dataset
  diagnoser:::core
  score_diagnoser:::core
  config --> recovery_policy
  resource_quantities --> resource_accounting --> node_eligibility --> group_placement
  volcano_job_adapter --> analyze_recovery_job
  group_placement --> analyze_recovery_job
  node_eligibility --> analyze_recovery_job
  recovery_policy --> recovery_candidates --> simulate_recovery --> plan_node_additions
  analyze_recovery_job --> simulate_recovery
  kube --> collect_recovery_evidence
  plan_node_additions --> live_cpu_recovery
  collect_recovery_evidence --> live_cpu_recovery
  live_cpu_recovery --> live_taint_recovery
  live_cpu_recovery --> live_mixed_recovery
  live_cpu_recovery --> evaluate_recovery
  diagnoser --> dashboard_prototype
  baseline_detector --> dashboard_prototype
  classDef core fill:#fde,stroke:#a36;
```
Note that `diagnoser` and `score_diagnoser` have **no imports from the project and nothing in the recovery side imports them**.

## D2.6 Data-flow diagram

```mermaid
flowchart TD
  Y[Scenario YAML + catalog] --> R[run_scenario / run_v2 / run_default]
  R -->|kubectl apply| K[(Kind + Volcano + KWOK)]
  K -->|pods, PodGroup, events| R
  R --> RAW[raw JSON] & CSV[runs.csv]
  CSV --> E[evidence columns only] --> D[diagnoser] --> DG[diag.csv]
  CSV --> B[baseline] --> BC[confusion.csv]
  T[truth.csv - answer key] --> S[score_diagnoser]
  DG --> S --> M[accuracy tables]
  K2[(isolated recovery namespace)] -->|snapshot| P[analyze / plan / simulate]
  P -->|UID-guarded create node / remove taint| K2
  K2 -->|pod bound?| V[result.json] --> EV[evaluation-summary.json]
```

---

# DELIVERABLE 3 — Detailed code correctness and implementation audit

## D3.1 Verified results (recomputed today, byte-identical to `results/`)

| Experiment | Runs | Metric | Value | Status |
|---|---|---|---|---|
| Baseline on v1 | 210 | accuracy | 150/210 = **71.4%** (0/30 capacity, 0/30 gang) | VERIFIED |
| Diagnoser on v1 | 210 | accuracy | 210/210 = 100% — **training-set accuracy** (rules written from v1) | VERIFIED |
| Diagnoser on v2 (held-out) | 120 | any-cause correct | **115/120 = 96%** | VERIFIED |
| Diagnoser on v2 | 120 | all-causes correct | **100/120 = 83%** (mixed: 0/15) | VERIFIED |
| Diagnoser on default-scheduler runs | 69 | any-cause correct | **45/69 = 65%** | VERIFIED |
| Preprocessing | 210 | consistency | 0 problems, 8,730 stale events removed | VERIFIED |
| Unit tests | 103 | pass | 103/103 OK in 0.01 s | VERIFIED |
| Held-out integrity | — | diagnoser frozen before v2 | `diagnoser-frozen` tag 07:35:15 UTC; first v2 run 07:36:37 UTC; file unchanged since (only moved `framework/`→`src/`) | VERIFIED (git) |
| Live recovery | 15 | success | 15/15 (cpu 5, taint 5, mixed 5) | FROM SAVED EVIDENCE |

## D3.2 Problems found (file · location · what · why · impact · fix)

**Issue 1 — Diagnoser noise filter is tied to one cluster topology and one message format.**
`src/diagnoser.py:68-74`. Selector mismatch is accepted only if *all* N nodes report it; taints only if >1 node reports it.
*Why wrong:* the default kube-scheduler reports **one reason per node**; for `v2-selector-zone` it says `1 node(s) had untolerated taint(s),
4 node(s) didn't match…` (the control-plane is counted under taint). 4 < 5 → the real selector cause is discarded.
*Impact:* the default-scheduler comparison shows **0/9 for selector mismatch** — this is a **diagnoser bug, not a default-scheduler weakness**.
If presented as "Volcano is better", a reviewer who reads the raw messages will catch it.
*Fix:* make the rule topology-aware (pass the list of eligible/"target" nodes, e.g. `type=kwok`, and judge counts against that), or treat
"selector + noise-taint covers all nodes" as selector mismatch. Because the diagnoser is frozen, release this as **diagnoser v2** and evaluate on
**new** data (do not re-score v2 as if it were still held-out).

**Issue 2 — "Exceeds cluster capacity" is diagnosed from absence of evidence.** `diagnoser.py:61-64`.
Any job stuck before pod creation (Queue closed, Queue capability/quota reached, Volcano controller down, admission webhook slow) would be labelled
`exceeds_cluster_capacity`. *Fix:* confirm with an actual capacity check (sum of allocatable memory/CPU vs request using `resource_accounting`),
and read the PodGroup `conditions`/Queue status; otherwise return `not_admitted_unknown`.

**Issue 3 — Any multi-pod failing job becomes "gang".** `diagnoser.py:77-80`. If `minAvailable > 1`, primary is always `gang_min_available`
regardless of why. Example: a 4-replica job with a wrong selector would be "gang". In v2, `v2-healthy-4pod-2cpu` was diagnosed `gang` (actually
correct — the scenario was infeasible, per your audit). *Fix:* report the per-node cause as primary when it applies to every pod, and use
"gang" when pods are individually placeable but not all together (the PodGroup message says "Schedulable" for some tasks — parse it).

**Issue 4 — Mixed causes cannot be fully diagnosed from messages.** `run_scenario.py:230` keeps only `events[-1]`, and Volcano itself reports only
the first failing predicate per node (e.g. `v2-mixed-cpu-selector` → only `5 Insufficient cpu`). Result: **0/15 all-causes** on mixed.
*Fix (strong research improvement):* you already have `node_eligibility.check_node`, which evaluates **every** blocker on every node. Use it as a
second, evidence-based diagnosis path ("model-based diagnosis") and compare it with the message-based diagnoser. This also connects your two halves.

**Issue 5 — Scheduling latency metric has 1-second resolution.** `run_scenario.py:130-148` subtracts `creationTimestamp` from
`PodScheduled.lastTransitionTime`; both are RFC3339 with **second** precision. **All 10 scheduled v2 runs = 1.0 s.** The `wall_clock_to_assignment_s`
(1.30–2.52 s) includes `kubectl apply` + `kubectl get` process start-up and a 1 s polling granularity.
*Fix:* use Volcano's Prometheus metrics (`volcano_e2e_scheduling_latency_milliseconds`, `e2e_job_scheduling_duration`) or a `kubectl get --watch` /
Python watch with local monotonic timestamps; poll at 100 ms. State the resolution explicitly.

**Issue 6 — Detection is a fixed timeout and windows differ across schedulers.** v1 20 s, v2 45 s, default ≤40 s with early stop 10 s after first
failure (`run_default.py:53-67`). *Impact:* timing comparisons between Volcano and default are not fair. *Fix:* same window and same polling for both.

**Issue 7 — Recovery is not driven by detection/diagnosis.** `scripts/live_*_recovery.py` hardcode the injected fault and the action; no file maps
a diagnosed cause to a recovery action. *Impact:* Objective 4 ("automated recovery") is demonstrated as **controlled, scripted** recovery, not as an
autonomous framework. *Fix:* see Deliverable 5, step 1.

**Issue 8 — Policy `mode: plan_only` is not enforced.** `recovery_policy.py:50-57` requires `plan_only`, yet the live scripts mutate the cluster.
*Fix:* add `mode: execute_owned_experiment` (or similar) and have executors refuse when the mode is `plan_only`.

**Issue 9 — Recovery evaluation evidence is not version-controlled.** `evaluate_recovery.py:139-144` verifies SHA-256 of files under `outputs/`,
which `.gitignore` excludes. A fresh clone cannot reproduce the "15/15" check. *Fix:* copy the referenced evidence folders into `results/recovery/evidence/`.

**Issue 10 — Recovery success rate is 100% by construction, small n, and timings include deliberate delays.**
cpu mean 6.92 s includes `time.sleep(4)` (`live_cpu_recovery.py:224`) + node init; mixed 13.89 s includes 10 s of deliberate blocked observation.
Only CPU-capacity and taint actions were executed live; memory, selector, gang and capacity were never recovered live.
*Fix:* report "time from action to assignment" (you already record `taint_patch_to_assignment_seconds`; add the same for node addition), add
memory/selector/gang trials, and include **negative** cases (e.g. exceeds-capacity where the policy must refuse) to show recovery *decision* accuracy.

**Issue 11 — Affinity / anti-affinity unsupported.** No scenario; `node_eligibility.py:29-35` raises on `affinity`; the diagnoser maps
"node affinity/selector" to selector only and has no rule for "didn't match pod affinity/anti-affinity rules". Objective 2 is partial.

**Issue 12 — Scoring precision is distorted by mixed-cause rows; no macro-F1/binary-detection report.** `score_diagnoser.py:51-58`.
*Fix:* report (a) binary detection (failure vs healthy) accuracy/P/R/F1, (b) single-cause macro P/R/F1 on the 105 single-cause v2 runs (you have
`results/v2_single_cause_105.csv`), (c) mixed-cause any/all separately. Wrap in `main()` and add tests.

**Issue 13 — False/stale documentation.** README:155-157 "uses only the standard library" (false: PyYAML, openpyxl, pandas, streamlit);
`dashboard_prototype/app.py:3-4` "Recovery is not implemented"; `dashboard/app.py:170` "Rule-based diagnoser — Not built yet"; README:33 says
`make` does not do automatic recovery (true, but contradicts the title's "Recovery" unless explained).

**Issue 14 — Hardcoded result numbers.** `src/build_workbook.py:120-129`. Currently correct (I checked), but should be computed.

**Issue 15 — Inconsistent failure handling between runners.** `run_v2.py:73-78` warns on teardown failure; `run_batch.py:53-57` stops. Make v2 stop too.

**Issue 16 — Untested core logic.** `diagnoser.py`, `score_diagnoser.py`, `plan_node_additions.py` have no tests (the planner is only exercised
live by `live_cpu_recovery.py`).

**Issue 17 — Infrastructure not reproducible from the repo.** No Volcano/KWOK install script or version; no scheduler config/queues. A reviewer
cannot rebuild the exact cluster. Volcano version determines event wording that the diagnoser depends on.

**Issue 18 — `exceeds_cluster_capacity` vs `insufficient_memory` is a Volcano admission artefact.** The difference is only whether the request is
above the *sum* of all node memory (`v2_gate.py:66-69`). Physically both are "not enough memory"; Volcano's enqueue/proportion logic simply refuses to
create pods in the second case. Present it that way. The default scheduler naturally says `Insufficient memory` for both, so its 0/12 is a
label-definition effect, not a failure.

**Minor:** `review/demo.sh:3,11` absolute paths; one-shot scripts use cwd-relative paths; `evaluate_recovery.py:46` hardcodes `arm64`;
`live_cpu_recovery.py:116,168,238` hardcode 4 CPU / 8 Gi / 16 CPU; `run_scenario.main` imports `run_batch` inside the function (works, but
circular in spirit); setup scripts `kubectl taint nodes --all` also taint the control-plane (fine only on a dedicated cluster — keep the context check).

No TODO/placeholder/mock implementation was found in executed code paths. Exception handling records errors instead of hiding them. No
credentials/secrets/IPs in the code.

## D3.3 Dataset analysis (Phase 5)

| Dataset | Source | Size | Labels | Role | Notes |
|---|---|---|---|---|---|
| v1 | **Your own** live Volcano runs on Kind+KWOK | 210 runs = 7 scenarios × 30 | `injected_cause` (7 classes, perfectly balanced) | Development (rules written from it) | 1 scenario per class → low variety; 100% is training accuracy |
| v2 | Your own, generated by `make_v2.py`, gated by `v2_gate.py` | 120 runs = 8 classes × 15, 27 scenarios | class + cause_1/cause_2 | **Held-out test set** | Balanced; 2 infra-failure runs excluded and kept separately (honest); 5 runs of one healthy scenario mislabeled (audited) |
| v2_default | Same v2 scenarios on default scheduler | 69 runs (no gang, no healthy-4pod) | as v2 | Comparison | Different observation window; diagnoser not designed for its messages |
| live | Dashboard demo runs | small | injected_cause | Demo only, not scored | — |
| external | Figshare Helm-chart configuration defects | 12 of 719 | Defect category | Motivation only | **Not connected** to detection; describes *configuration defects in charts*, not observed scheduling failures; source files are gitignored |

- **Missing values:** latency columns are empty for unscheduled runs (correct — no scheduling happened). No missing labels (checked by `build_dataset.py`).
- **Duplicates:** none (checked by `preprocess_dataset.py` and `build_dataset.py`).
- **Leakage:** none found — the diagnoser receives only allow-listed evidence columns; the answer key is in separate files. v1/v2 are disjoint and
  v2 was collected after the freeze.
- **Real vs simulated:** the **scheduler and its messages are real** (real Volcano, real kube-scheduler, real API server); the **nodes are
  simulated** (KWOK), and faults are **injected**. Say exactly this. There is no production trace.
- **Suitability:** good for a controlled study of diagnosis accuracy; limited variety (messages within a class are nearly identical — see
  `results/v1_evidence_variants.csv`), so a high accuracy mostly shows the rules match Volcano's wording. There is no ML, so no train/test split
  issue beyond the v1/v2 development/test separation, which is handled correctly.

## D3.4 Volcano and Kubernetes integration (Phase 7)

| Item | Finding |
|---|---|
| Volcano used for real? | **Yes** — Volcano Job CRD, `schedulerName: volcano`, PodGroups read from the API, gang `minAvailable`. |
| Install | Helm (transcript `logs/development/step3_install.log`); **version not recorded; no script in repo**. |
| Queues | Not used explicitly (default queue). No `Queue` manifests. |
| Scheduler config | Not customised; no `volcano-scheduler.conf` in repo. |
| RBAC | Uses your kubeconfig admin user; no ServiceAccount/Role for the framework (fine for a lab; mention as future work for an in-cluster controller). |
| Requests/limits | CPU/memory requests set per scenario; limits not used (OK). |
| Selectors/taints | `type: kwok` selector + KWOK toleration in all scenarios; injected selectors/taints as faults. |
| Events | `FailedScheduling` events filtered by pod UID (correct). |
| API versions | `batch.volcano.sh/v1alpha1` Job, `scheduling.volcano.sh` PodGroup — valid for current Volcano. |
| Recovery execution | `kubectl create node` (KWOK), status subresource patch, JSON-patch with `test` ops, `delete --raw` with UID preconditions. Correct and safe. |
| Mismatch | Default-scheduler runs use plain Pods (no PodGroup), so gang behaviour cannot be compared — gang class was rightly excluded. |

---

# DELIVERABLE 4 — Honest completion report

## D4.1 Objective-versus-implementation table

| # | Research objective | Existing implementation | Files | Evidence from code | Status | Required changes |
|---|---|---|---|---|---|---|
| 1 | Detect scheduling/config problems that prevent scheduling | Timeout-based detection of unbound pods + evidence capture | `run_scenario.py`, `run_default.py` | `all_pods_placed` (l.65), `collect_evidence` (l.151) | **Complete** (simple) | Report binary detection P/R/F1; same window across schedulers |
| 2 | Identify causes: CPU, memory, node constraints, affinity/anti-affinity, taints, config errors | Rule diagnoser: CPU, memory, capacity, selector, taint, gang | `diagnoser.py`; `node_eligibility.py` (recovery side) | `parse_event`, noise filter, gang rule | **Partial** | Add affinity/anti-affinity; fix topology rule; mixed causes via eligibility checker |
| 3 | Use Volcano for batch/AI-ML scheduling | Volcano Jobs, PodGroups, gang scenarios | `scenarios/**`, `run_scenario.py`, `volcano_job_adapter.py` | `schedulerName: volcano`, `minAvailable` | **Partial** | Pin/script install; show *why* Volcano helps (gang vs default partial placement experiment); queues |
| 4 | Automated recovery: retry, modify scheduling decisions safely, reschedule | Planner + 3 scripted live recoveries (add node, remove owned taint, both) | `plan_node_additions.py`, `simulate_recovery.py`, `scripts/live_*` | 15/15 saved trials | **Partial** | Closed loop from diagnosis; more causes; retry/back-off; enforce cumulative budgets |
| 5 | Evaluate detection accuracy, recovery success, recovery time, scheduling latency | Accuracy scoring; recovery aggregate; latency columns | `score_diagnoser.py`, `evaluate_recovery.py` | Results reproduce | **Partial** | Fix latency; F1 tables; action-to-assignment timing; fair baselines |

## D4.2 Metrics check (Phase 9)

| Metric | Implemented? | Formula correct? | Comment |
|---|---|---|---|
| Detection accuracy (binary) | Not reported separately | — | Derivable: on v2, 115/120 under the pre-registered labels (the 5 healthy-4pod runs truly failed), 120/120 after the audit. Report it. |
| Diagnosis accuracy | Yes | Yes | any/all-correct definitions are sound and documented. |
| Precision / Recall / F1 | Baseline: P/R/F1 per class. Diagnoser: P/R only | Yes, but see Issue 12 | Add macro-F1; separate mixed. |
| Recovery success rate | Yes (`aggregate`) | successes/attempts — correct | n=5/scenario; by-construction success. |
| Recovery time | Yes | Measured with monotonic clock — correct | Includes fixed sleeps; report action-to-assignment. |
| Scheduling latency | Columns exist | Formula OK, **resolution 1 s** | Not usable as-is (Issue 5). |
| Scheduling success rate | Implicit (`scheduled`) | — | Report per scheduler with the same window. |

**Baseline fairness.** (a) *Message baseline vs diagnoser* on the same evidence — **fair**. (b) *Default scheduler* — **not a fair scheduler
comparison**: different windows, gang excluded, the diagnoser was tuned to Volcano messages, and the selector result is a diagnoser bug. (c) *Volcano
without recovery vs Volcano with recovery* — **not run** (only implied: before recovery the job is Pending, after it is bound). Recommended baselines in D5.

## D4.3 Completeness checklist (Complete = 1, Partial = 0.5, Missing = 0)

| Component | Status | Evidence | Missing work |
|---|---|---|---|
| Kubernetes integration | Complete | kind config, kubectl wrapper, UID-safe evidence | Version-pinned setup script |
| Volcano integration | Partial | Volcano Jobs/PodGroups/gang | Install script + version, queues/config, Volcano-vs-default gang experiment |
| Workload generation | Complete | 7 v1 + 27 v2 scenarios, generator + gate | Affinity scenarios |
| Failure detection | Complete | `run_scenario.py` | Binary metrics; shared window |
| Root-cause diagnosis | Partial | `diagnoser.py`, 96% held-out | Affinity, topology fix, mixed causes, tests |
| Recovery mechanism | Partial | planner + 3 live demos, 15/15 | Closed loop, more causes, retry policy |
| Dataset integration | Partial | own datasets fully integrated | External dataset not connected (fine if called motivation) |
| Evaluation | Partial | accuracy reproduces | Latency broken, F1, recovery timing |
| Baseline comparison | Partial | message baseline fair | Fair scheduler comparison; no-recovery baseline |
| Testing | Partial | 103 tests pass | Diagnoser/scorer/planner untested; no integration test |
| Documentation | Partial | extensive | Stale/false statements, missing requirements |

Score = (3 × 1 + 8 × 0.5) / 11 = **7/11 ≈ 64% → "Partially Complete"** (detection/diagnosis ≈ mostly complete; recovery/evaluation partial).

## D4.4 The 10 most important problems to fix before the review

1. **Recovery is not connected to detection/diagnosis** (Issue 7) — the title promises a framework; build the loop.
2. **Scheduling-latency numbers are meaningless (all 1.0 s)** (Issue 5) — remove or re-measure before anyone asks.
3. **Default-scheduler 0% selector is a diagnoser bug** (Issue 1) — do not present it as a scheduler weakness; explain or fix as diagnoser v2 on new data.
4. **Affinity/anti-affinity missing** (Issue 11) — an explicitly stated objective.
5. **Diagnoser has zero unit tests** (Issue 16) — your main contribution must be tested.
6. **Recovery evidence lives only in gitignored `outputs/`** (Issue 9).
7. **Recovery metrics are by-construction, n=5, include sleeps** (Issue 10) — re-report honestly, add action-to-assignment time and negative cases.
8. **Absence-of-evidence capacity rule and over-eager gang rule** (Issues 2-3) — at least explain them as known limitations.
9. **No reproducible Volcano/KWOK installation with versions** (Issue 17) + missing `requirements.txt` (Issue 13).
10. **Stale/false documentation** (Issue 13) and hardcoded results (Issue 14).

---

# DELIVERABLE 5 — Prioritized action plan

### P0 — before the review (highest value per hour)

1. **Closed-loop orchestrator `src/recover.py` (new file, reuses existing code).** For one Job: collect evidence → `diagnoser.diagnose` **and**
   `analyze_recovery_job.analyze_job` → map cause to action via the policy (`insufficient_cpu/memory` → `plan_node_additions`;
   `untolerated_taint` with recorded ownership → remove owned taint; `node_selector_mismatch` → add allowed labelled node *or* "report only";
   `exceeds_cluster_capacity` → refuse/flag; `gang_min_available` → node addition for the minimum group) → re-check → execute with the existing
   UID-guarded helpers (move `command/get/create/wait_for` from `live_cpu_recovery.py` into `src/recovery_executor.py`) → verify binding → record
   `detected_at`, `diagnosed_at`, `action_at`, `bound_at`. Enforce `max_repair_actions` and `recovery_timeout_seconds` cumulatively (prevents loops).
2. **Fix latency measurement:** sub-second polling + local monotonic timestamps from a watch; or scrape Volcano scheduler metrics. Drop
   `api_timestamp_latency_s` from claims.
3. **Write `tests/test_diagnoser.py`:** golden messages copied from v1, v2 and default runs (incl. the selector case that fails today), plus the
   scorer (wrap `score_diagnoser` in `main()`).
4. **Metrics script** `src/report_metrics.py`: binary detection P/R/F1, single-cause macro P/R/F1 (105 runs), mixed any/all, recovery success with
   denominators and action-to-assignment times; feed `build_workbook.py` from it.
5. **Housekeeping:** `requirements.txt`; fix README/dashboard statements; copy recovery evidence into `results/recovery/evidence/`; remove absolute paths
   from `review/demo.sh`; archive `dashboard/`.

### P1 — research strength

6. **Diagnoser v2** (topology-aware noise rule, explicit gang vs per-node rule, verified capacity rule, affinity/anti-affinity rules) → freeze →
   collect **Dataset v3** (include affinity, anti-affinity, multi-replica selector failures, queue-closed negative cases) → score once.
7. **Model-based diagnosis** using `node_eligibility` for all blockers; compare with message-based (directly addresses mixed causes 0/15).
8. **Fair baselines:** (a) default scheduler vs Volcano on a *gang* workload measuring partial placement / deadlock / wasted CPU-seconds —
   this is where Volcano genuinely wins and justifies your choice; (b) Volcano **without** recovery vs **with** recovery: time-to-bound and
   success within T minutes over the same fault set.
9. **Install scripts** with pinned Volcano + KWOK versions; record versions in every raw JSON.

### P2 — completeness

10. Retry/back-off policy (exponential, capped) for transient failures; queue/quota scenarios; memory/selector/gang live recovery trials (≥10 each);
    in-cluster controller with a ServiceAccount + least-privilege RBAC (future work is acceptable).

---

# Final documentation for presentation (Phase 12)

**1. Overview.** A lab framework that injects scheduling faults into a Kubernetes cluster running the Volcano batch scheduler, detects stuck
workloads, diagnoses the cause from scheduler evidence with a rule-based diagnoser, and — in controlled experiments — recovers them safely by adding
simulated capacity or removing an owned fault taint.

**2. Problem statement.** When a batch/AI job cannot be scheduled, Kubernetes only leaves terse, per-node messages (or none at all for Volcano
admission failures). Operators must guess the cause and fix it by hand.

**3. Motivation.** Batch/AI jobs need gang scheduling; a stuck gang wastes GPUs/CPUs and time. Public defect data (12 pod-scheduling defects in
Helm charts) shows such misconfigurations occur in practice.

**4. Existing system.** Default kube-scheduler + manual `kubectl describe`; Volcano provides gang scheduling but no root-cause diagnosis or repair.

**5. Limitations of existing system.** Messages list one reason per node; Volcano admission failures leave no message; no automated, safe repair.

**6. Proposed system.** Evidence capture (pods + PodGroup + UID-matched events) → rule-based diagnoser (6 causes, noise-aware, gang-aware) →
feasibility analysis → bounded, policy-limited recovery with verification.

**7–8. Architecture and modules.** See D2.3, D2.5, D2.6 and D1.3.

**10. Algorithms.** See D2.4.

**12. Dataset.** See D3.3. **13. Experimental setup.** kind v1.34.11 (1 control-plane, 1 worker) + 3 KWOK nodes (4 CPU/8 GiB, ~3.9 CPU free after
daemon pods); Volcano via Helm (version to be recorded); Python 3.12; wait windows 20 s (v1) / 45 s (v2).

**14–15. Metrics and current results.** See D3.1 and D4.2. Say "96% (115/120) any-cause on a held-out set collected after the diagnoser was
frozen; 83% all-cause; baseline 66.7% on the 105 single-cause runs vs diagnoser 95.2%; recovery 15/15 controlled trials".

**16. Limitations.** Simulated nodes; injected faults; message-wording dependence on Volcano version; affinity not covered; mixed causes partly
visible; recovery scripted per fault; latency not measured precisely; n=5 recovery trials.

**17. Future enhancements.** Deliverable 5.

**18. Conclusion.** Evidence-based diagnosis on real Volcano behaviour clearly beats keyword matching (especially for gang and admission failures
the baseline cannot see), and safe recovery is feasible in controlled settings; closing the loop and broadening fault types are the next steps.

## Commands

```bash
# offline (no cluster) — VERIFIED today
make test                      # 103 unit tests
make evaluate                  # recompute v1/v2/default diagnoses + scores into outputs/evaluate.*/

# cluster setup (NOT EXECUTED in this audit; Volcano/KWOK install steps are not in the repo)
kind create cluster --config deploy/kind-volcano.yaml
#   install Volcano (Helm) and KWOK controller — versions must be recorded
kubectl apply -f deploy/kwok-nodes.yaml
make check                     # Docker, context, nodes, Volcano + KWOK deployments

# live experiments (NOT EXECUTED in this audit)
make demo                      # 4 scenarios → diagnose → score
make                           # tests + 7 scenarios once → validate → baseline → diagnose → score
make prepare && make run && make validate && make baseline && make diagnose && make score
.venv/bin/python src/run_scenario.py taint-01 --wait 20 --output-csv /tmp/x.csv --raw-dir /tmp/raw

# recovery (review mode prints the plan; --execute mutates the dedicated cluster)
.venv/bin/python scripts/live_taint_recovery.py
.venv/bin/python scripts/live_taint_recovery.py --execute
.venv/bin/python scripts/evaluate_recovery.py --execute --additional-trials 4

make dashboard                 # http://localhost:8599
```

## Likely review-panel questions with answers grounded in the code

1. **Where is Volcano actually used?** Every scenario is a `batch.volcano.sh/v1alpha1` Job with `schedulerName: volcano`; evidence includes the
   Volcano PodGroup found by owner UID (`run_scenario.py:107-115`).
2. **Why Volcano instead of the default scheduler?** Gang scheduling (`minAvailable`) — the default scheduler cannot express "all-or-nothing", so we
   excluded gang from the default runs. *(Be ready: you have not yet measured the deadlock/partial-placement benefit — P1 step 8.)*
3. **How do you avoid the diagnoser cheating?** It receives only an allow-list of evidence columns (`diagnoser.py:96`); labels live in separate
   truth files; it was frozen and tagged before v2 was collected (git timestamps 07:35 vs 07:36 UTC).
4. **Why is v1 100%?** It is the development set the rules were written from; the honest number is v2: 96% any / 83% all.
5. **Why does mixed-cause score 0% all-correct?** Volcano reports only the first failing reason per node (e.g. "5 Insufficient cpu"), so the second
   cause is invisible in messages. The eligibility checker can see all blockers — planned as model-based diagnosis.
6. **Why did the default scheduler score 65%?** Two reasons: the capacity class is a Volcano-specific admission behaviour (default says "Insufficient
   memory", which is physically right), and the diagnoser's noise rule mis-handles the default scheduler's per-node reporting for selectors (a known bug).
7. **What is "exceeds cluster capacity"?** A request larger than the cluster's total memory; Volcano's enqueue step never admits the PodGroup, so no
   pods and no events exist. We detect it from that silence — a known limitation (could also be a closed queue).
8. **How is recovery made safe?** Allow-listed actions only; only resources created and labelled by this run are touched; every mutation is a
   JSON-patch with `test` on UID/resourceVersion; deletes use UID preconditions; budgets on nodes/CPU/memory; review mode by default.
9. **Is recovery automatic?** Execution, verification and cleanup are automatic; the choice of action is currently fixed per experiment. Connecting
   the diagnoser to action selection is the next step.
10. **Can recovery loop forever?** Each run performs at most 1–2 actions, waits ≤30 s for binding and exits; policy limits `max_repair_actions=6`,
    `recovery_timeout_seconds=300`.
11. **Why KWOK nodes — isn't that fake?** The nodes are simulated but the API server, Volcano scheduler and kube-scheduler are real, so scheduling
    decisions and messages are real. It allows 16-CPU/128-GiB experiments on a laptop. Application execution is not tested.
12. **How do you measure scheduling latency?** Currently from API timestamps, which have 1 s resolution — we are replacing it with sub-second watch
    timing / Volcano metrics. (Say this proactively.)
13. **Is there ML?** No. The diagnoser is deterministic and explainable (every diagnosis has a `reason` string). With ~7 message patterns per class,
    rules are more appropriate than a learned model; an ML model would need varied real-world traces.
14. **What is the dataset?** Self-generated: 210 dev runs + 120 held-out test runs + 69 default-scheduler runs, all from a real cluster, with raw JSON
    and SHA-256 integrity files; the external Figshare data (12 records) is motivation only.
15. **What happened with the healthy 4-pod scenario?** The design gate ignored 100 m daemon CPU per node, so it was infeasible; documented after
    scoring without changing labels; both pre-registered and audited scores are reported.
