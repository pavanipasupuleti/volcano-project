# Volcano Scheduling Diagnosis and Guarded Recovery: Full Project Report

Date of review: 2026-12-04. Branch `codex/audit-fixes`, HEAD `c162bb0` (43 commits).
This is the single consolidated report. It replaces the overlapping guides listed in section 12.

Scope of this review: every folder was mapped and every file was counted. The core code,
the Makefile, the policies and the results were read directly. The remaining code was checked
with searches, reference tracing and by running the offline commands. No cluster command was run.
The external reference PDFs were not read.

---

## 1. Summary

**What the project is.** A research prototype on a laptop. It creates Kubernetes scheduling
problems on purpose, records what the Volcano batch scheduler reports, and tries to name the cause.
It then tests a bounded, evidence-driven repair on simulated (KWOK) nodes inside a dedicated
test cluster, verifies the result, and cleans up.

**Status in one table.**

| Part | Status today | Evidence |
|---|---|---|
| Fault-injection dataset (v1, v2, default scheduler) | Built, frozen, scored | `data/processed/`, `data/v2/`, hash verified |
| Message-text baseline | Built and scored | v1 150/210 (71.4%), v2 single-cause 70/105 |
| Rule-based diagnoser | Built and frozen. v2 is the held-out measure | v2 micro-F1 0.902 (recomputed today) |
| Offline v3 snapshot evaluation (synthetic) | Built and reproducible | 28/28 structural vs 12/28 baseline |
| Connected recovery engine (observe, diagnose, plan, act, verify, clean up) | Implemented. 7 of 10 smoke records met their expected outcome; 3 did not (section 6.4) | 3 mixed-fault timing runs all succeeded; cleanup verified in every record |
| Live timing numbers | Small sample (n=3) in one environment | `results/priority4_mixed_timing/` |
| Review website | Works offline | Built and tested today |
| Clean-machine installation | **Not done** | No requirements file, no Volcano/KWOK install script |
| Git history matches working tree | **No.** 121 files untracked, 4 modified | `git status` |
| Paper (`paper/`) | Empty folder | No manuscript exists |

**Verified today (offline, no cluster):**
- `make test` / unittest: **222 tests, all pass.**
- `make evaluate`: recomputed v1, v2 and default-scheduler scores. They match the saved results.
- `make review-evaluate`, `make timing-summary`, `make dashboard-build`, `make recovery-review CASE=mixed`: all run.
- `make check`: **blocked** by the pause marker (see problem P1).
- Integrity: `data/processed/runs.csv` SHA-256 matches `docs/integrity/` and `dataset/SOURCES.txt`.

**Top items to act on** (details in section 11):
1. The connected-recovery code (121 files) is not committed. Back it up or commit it first.
   Also, 3 of 10 smoke records ended unexpectedly (2 guarded-patch failures, 1 refusal). They are
   disclosed in `docs/audits/PRIORITY2_ACCEPTANCE.md` but were not investigated further (P23).
2. The pause marker works backwards for "resume", and it blocks the read-only `make check`.
3. The recovery policy `mode: plan_only` is written but never enforced.
4. Reproducibility: no requirements file; the cluster install steps are not in the repo.
5. The latency metric has 1-second resolution, so it cannot support latency claims.
6. v1 accuracy (1.0) is in-sample. Only v2 (0.90) is held out. Present it that way.
7. Cleanup takes about 113 s, while the headline workflow time is 2.8 s. State both.
8. Several documents say recovery "is not implemented". That is out of date.

---

## 2. Concepts in plain language

- **Pod**: the smallest unit Kubernetes schedules. A pod asks for CPU and memory, and may have
  selectors (it wants a node with a given label) and tolerations (it may land on a tainted node).
- **Scheduler**: decides which node each pod goes on. When it cannot, the pod stays `Pending` and
  the scheduler writes a message such as `0/5 nodes are available: 3 Insufficient cpu ...`.
- **Volcano**: a batch scheduler for Kubernetes. Its key feature here is **gang scheduling**: a job
  with `minAvailable = N` starts only if N pods can all run together.
- **PodGroup**: Volcano's record of a gang and its state.
- **Taint and toleration**: a node taint blocks pods that do not tolerate it.
- **KWOK** (Kubernetes WithOut Kubelet): fake nodes that report capacity without running real
  containers. They let a laptop imitate large nodes. Scheduling on them proves nothing about
  whether an application runs.
- **kind**: runs a small Kubernetes cluster inside Docker. This project uses one control-plane node
  and one worker.
- **Fault injection and answer key**: each run is created with a known cause (`injected_cause`).
  The diagnoser is scored against that key, and it never reads it.

---

## 3. Test environment (recorded in `outputs/priority4-mixed-timing/environment.json`)

| Item | Recorded value |
|---|---|
| Host | macOS 27.2.1, Apple Silicon (arm64) |
| Python | 3.12.10 (project venv in `.venv/`, Python 3.12) |
| Docker Desktop | 4.49.0, Engine 28.5.1 |
| kind | v0.33.0 |
| Kubernetes node image | `kindest/node:v1.34.11`, pinned by digest (`deploy/kind-volcano.yaml`) |
| Volcano scheduler | `docker.io/volcanosh/vc-scheduler:v1.15.3` |
| KWOK controller | `registry.k8s.io/kwok/kwok:v0.7.0` |
| kubectl context | `kind-volcano-project` (cluster name `volcano-project`) |

Cluster topology (`deploy/`):
- kind: 1 control-plane, 1 worker (labelled `role=real-worker`).
- KWOK: 3 simulated nodes, `kwok-node-0..2`, each 4 CPU / 8 Gi / 110 pods, label `type=kwok`,
  annotation `kwok.x-k8s.io/node=fake`, taint `kwok.x-k8s.io/node=fake:NoSchedule`.
- Workload image everywhere: `registry.k8s.io/pause:3.10` (no real work runs).
- Per the older guide (not re-measured today), `kindnet` and `kube-proxy` reserve CPU, so each KWOK
  node has about 3.9 CPU usable.

---

## 4. Architecture and pipelines

### 4.1 Legacy experiment pipeline (paused; used to build v1, v2 and default datasets)

```
scenario YAML + optional setup/teardown scripts
   -> run_scenario.py / run_batch.py / run_v2.py / run_default.py
      (kubectl apply in a scoped namespace; poll pods, PodGroup and events for --wait seconds)
   -> raw JSON per run (data/raw, data/v2/raw, data/v2/default_raw)
   -> runs.csv (one row per run; evidence columns + injected_cause as answer key)
   -> baseline_detector.py   (regex on message text, the baseline)
   -> diagnoser.py           (rules on evidence columns only; never reads the answer key)
   -> score_diagnoser.py     (strict scoring against the separate truth file)
```

Scenario catalog v1 (`scenarios/v1/scenario_catalog.csv`), 7 scenarios:
`healthy-01`, `cpu-shortage-01` (16 CPU on 4-CPU nodes), `memory-shortage-01` (12Gi on 8Gi nodes),
`cluster-capacity-01` (64Gi, more than the whole cluster), `selector-mismatch-01` (label `disktype=ssd`
absent), `taint-01` (all nodes tainted, no toleration), `gang-unsat-01` (gang of 8, 3 CPU each).

Scenario set v2 (`data/v2/v2_catalog.csv`): 27 scenarios across 8 classes, 15 runs each (120 runs).
Classes: `healthy`, `insufficient_cpu`, `insufficient_memory`, `exceeds_cluster_capacity`,
`node_selector_mismatch`, `untolerated_taint`, `gang_min_available`, `mixed_cause`.

### 4.2 Diagnosis

- **Baseline** (`src/baseline_detector.py`): string matching on the scheduler message text.
  `MESSAGE_RULES` starts at line 19.
- **Diagnoser** (`src/diagnoser.py`): reads only the evidence columns (`scheduled`, `pod_states`,
  `podgroup_phase`, `podgroup_message`, `pod_event_message`, `run_error`). It applies three
  kinds of rule: a noise filter, a minAvailable gang rule, and a priority order.
  Its own docstring says the rules came from the v1 messages.
- **Structural diagnosis** (`src/diagnosis_workflow.py`, `src/node_eligibility.py`,
  `src/group_placement.py`): used by the recovery path. It checks every blocker on every node,
  not only the first reported one. That addresses the "mixed causes" blind spot of the message
  approach.

### 4.3 Connected recovery (the newer path)

Entry point: `scripts/run_recovery_smoke.py --case <case>` (review only by default;
`--execute` to run). The chain is:

```
create a private namespace  (recovery-smoke-<12 hex>)
  -> create one KWOK baseline node (4 CPU / 8Gi / 110 pods, annotation kwok.x-k8s.io/node=fake)
  -> create one Volcano Job (schedulerName volcano, nodeSelector type=kwok + experiment label)
  -> collect_recovery_evidence.collect()         read-only observation, scoped to the context
  -> diagnosis_workflow.diagnose()               structural checks
  -> recovery_orchestrator.propose()             plan from observations + policy + ownership only
  -> collect again, propose again                fresh validation before any mutation
  -> RecoveryExecutor.apply(first action)        one action, write-ahead intent, guarded patch
  -> observe again; repeat until no_action / refused / budget reached
  -> finalize(): delete owned resources, verify cleanup
  -> result.json; acceptance check against the expected outcome for the case
```

Allowed actions (`deploy/recovery-policy.json`):
- `remove_owned_test_taint`: only taints recorded as created by this experiment, from an
  allowlist (`injected/fault`, `injected/maintenance`).
- `add_simulated_node`: only KWOK-annotated nodes, only inside the experiment label pool.

Design rule: the planner receives observations, policy and ownership records. It does not
receive the case name or the injected cause. The case name is used only to build the workload
and to check the expected outcome afterward.

### 4.4 Safety controls in the code

| Control | Where | Notes |
|---|---|---|
| Explicit context and namespace for every kubectl call | `src/execution_scope.py`, `src/kube.py` | Refuses blank contexts, overrides such as `--context`/`-n`, and all-namespace writes |
| Global pause marker | `LIVE_EXPERIMENTS_PAUSED` (root file) | Checked by `launch()`, `recovery_launch()` and several scripts. See P1 |
| Shared process lock | `src/experiment_lock.py`, `src/experiment_session.py` | `flock` based. Stops two experiments from running at once on this machine |
| Durable session journal | `src/experiment_session.py`, `src/recovery_executor.py` | Records every created object; failed runs keep their journal |
| Owned-taint ownership | recovery policy `require_recorded_taint_ownership` | Unowned taints are never removed |
| Budgets | `recovery-policy.json` `limits` | Action count, nodes, CPU, memory, timeouts (see section 10) |
| Fixed fault scripts | `src/experiment_session.py` `fault_script()` | The frozen `kubectl taint nodes --all ...` scripts are parsed, not executed. Only pool nodes are tainted |
| Bounded taint permission | `deploy/taint-execution-policy.json` (`enabled: false`) | Blocks the older `recover_owned_taint.py --execute` path until enabled |

Note: `scenarios/*/*.setup.sh` contain `kubectl taint nodes --all`. They are safe only because
the session never runs them directly. If they were run by hand, they would taint every node in
the current kubectl context, including the control plane.

### 4.5 Review website

`make dashboard` runs `scripts/serve_review.py`. It reads saved JSON results, checks the case
coverage, writes a static site to `outputs/review-site-*/site/`, and serves it at
`http://127.0.0.1:8599` (loopback only, read-only). The browser never contacts Kubernetes.
The site reads three files: `data/v3_preliminary/truth.json`,
`results/v3_preliminary/metrics.json`, and `results/priority4_mixed_timing/timing_report.json`.

---

## 5. Datasets

| Dataset | Role | Runs | Main files | Notes |
|---|---|---|---|---|
| v1 | Development (diagnoser rules written from it) | 210 = 7 scenarios x 30 rounds | `data/processed/runs.csv`, `v1_evidence.csv`, `v1_truth.csv`, `run_events.csv` (540 rows), `data/raw/*.json` (210) | Hash of `runs.csv` verified today |
| v2 | Held-out test set for the frozen diagnoser | 120 = 8 classes x 15 | `data/v2/v2_runs.csv`, `v2_truth.csv`, `v2_plan.csv`, `raw/` (120) | 105 single-cause + 15 mixed. Infrastructure failures listed separately (5 rows) |
| v2 default | Same scenarios on the Kubernetes default scheduler | 69 | `data/v2/default_runs.csv`, `default_raw/` | Used only for comparison |
| v3 preliminary | Synthetic snapshots for offline evaluation | 36 snapshots (28 cause-scored, 24 recovery comparisons) | `data/v3_preliminary/` (snapshots, ownership, truth.json, freeze.json, manifest.json) | Generated by the project itself. Not external validation |
| Live timing | Isolated mixed-fault live runs | 3 (campaign) | `results/priority4_mixed_timing/` | Single environment |
| Live demo | Panel demo runs (legacy runner) | 17 rows | `data/live/live_runs.csv`, `data/live/raw/` | Written by the dashboard demo page |
| External reference | Published Kubernetes configuration-defect dataset (FIGSHARE-2024-09-12) | 36 PDFs, 8 spreadsheets, 3 zips | `data/external/` (gitignored) | Reference only; not the project's own work. Contains macOS metadata files |
| Packaged copy | Same data, packaged for handover | 399 rows | `dataset/` (runs, messages, labels, scenarios, xlsx, data dictionary) | Duplicates `data/processed` and `data/v2` |

---

## 6. Results (recomputed or verified today)

### 6.1 Historical datasets (`make evaluate`, output `outputs/evaluate.HhQjBE/`)

| Method | Data | Result | Caveat |
|---|---|---|---|
| Message baseline | v1, 210 runs | 150/210 = 71.4% | Fails `exceeds_cluster_capacity` and `gang_min_available` (0/30 each) |
| Diagnoser | v1, 210 runs | micro-F1 1.00 | **In-sample.** The rules were written from these messages |
| Diagnoser | v2, 120 runs | micro-F1 0.902; any-cause correct 115/120; all-causes correct 100/120 | Held-out. Mixed causes: 0/15 all-causes correct |
| Baseline | v2 single-cause, 105 runs | 70/105 = 66.7% | Same two blind spots |
| Diagnoser | v2 single-cause, 105 runs | 100/105 = 95.2% | Misses are the 5 infeasible healthy-4pod runs |
| Diagnoser | default scheduler, 69 runs | 45/69 = 65% (micro-F1 0.667) | The `node_selector_mismatch` misses are attributed to the diagnoser's topology rule, per the Dec 2 audit (see P7) |

The default-scheduler numbers in the workbook are typed in by hand (P9). They match the recomputed
values above.

### 6.2 v3 preliminary (synthetic, offline; `make review-evaluate`)

| Method | Exact cause-set accuracy (28 cases) |
|---|---|
| Message baseline | 12/28 = 42.9% |
| Structural diagnosis | 28/28 = 100% |
| Structural without reservations (ablation) | 12/28 = 42.9% |
| Structural without selectors/taints (ablation) | 16/28 = 57.1% |

Modeled recovery (24 blocked cases, counterfactual model, no live action):

| Strategy | Modeled feasible | Refused | Infeasible |
|---|---|---|---|
| No action | 0/24 | 0 | 24 |
| Fixed one node | 11/24 (46%) | 0 | 13 |
| Evidence-driven | 19/24 (79%) | 5 | 0 |

The metrics file lists its own limitations, including: small homogeneous pools, template messages,
the same team designed the generator and the diagnoser, and "no live execution or recovery timing
is implied by this dataset."

### 6.3 Live mixed-fault timing campaign (`results/priority4_mixed_timing/`, n = 3)

| Stage | Median | Range |
|---|---|---|
| Setup (namespace, baseline node, job) | 4.18 s | 4.09–4.29 s |
| Workflow wall time (excluding setup and cleanup) | 2.81 s | 2.77–3.10 s |
| Detection to assignment | 2.60 s | 2.57–2.89 s |
| First action to assignment | 2.39 s | 2.37–2.66 s |
| **Cleanup** | **112.9 s** | 110.1–113.1 s |
| Whole experiment wall time | 119.8 s | 117.4–120.2 s |

All three runs: `successful_repair`, cleanup `verified`, two actions each (one owned-taint removal
and one simulated node added). The campaign covers only the mixed case. The workflow numbers are
small, and the cleanup number is about 40 times larger. Report both.

### 6.4 Smoke runs (`outputs/connected-smoke-*/result.json`, read today)

| Folder | Case | Status | Cleanup | Actions | Met expectation? |
|---|---|---|---|---:|---|
| `1510ecdc4ea7` (4 Dec) | memory | successful_repair | verified | 1 | Yes |
| `20a338dc1ffe` (4 Dec) | gang | successful_repair | verified | 1 | Yes |
| `fff89d19f058` (4 Dec) | taint | successful_repair | verified | 1 | Yes |
| `7ef41a2cc88d` (3 Dec) | cpu | successful_repair | verified | 1 | Yes |
| `c5ba7fef7b3d` (3 Dec) | mixed | successful_repair | verified | 2 | Yes |
| `906c5aed4dbd` (3 Dec) | healthy | no_action | verified | 0 | Yes |
| `4f1d7956b21c` (3 Dec) | unsupported | refused | verified | 0 | Yes (correct refusal) |
| `4323d88a9373` (3 Dec) | healthy | execution_failure | verified | - | **No** |
| `8f07fd12b1f7` (3 Dec) | memory | execution_failure | verified | - | **No** |
| `ec4a48e5eda2` (3 Dec) | mixed | refused, "Unsupported or uncertain blockage" | verified | 0 | **No** |

The two `execution_failure` records stopped at a guarded `kubectl patch` on the baseline node. The
JSON-patch `test` operations on `uid`, `resourceVersion` and `labels` did not match, so the API
refused the change. The guard worked as designed: nothing was changed and cleanup was verified.
The cause of the mismatch (most likely the node's labels changing during setup) was not
investigated. The `mixed` refusal is a case that should have been repaired. Its generic reason
means the planner returned its default refusal, and the cause was not traced.

The three failed records are from the 3 Dec batch. The four records from 4 Dec, and the three
timing runs, were recorded after that batch. Whether the later code fixed the causes was not
verified.

These records include observations, diagnoses, plans, validation records, action intents,
workflow results and cleanup results. Use them as evidence of integration only (see
`docs/design/connected-recovery.md`).

---

## 7. Folder-by-folder map

Verdicts: **Keep** (needed by code, data or the research record), **Archive** (historical;
move out of the working tree), **Remove?** (candidate for deletion after you confirm).
Nothing has been deleted in this review.

| Location | Files | What it is | Verdict |
|---|---:|---|---|
| `/` root | 5 | `README.md`, `Makefile`, `.gitignore`, `LIVE_EXPERIMENTS_PAUSED` (pause marker), `PROJECT_REVIEW_GUIDE.md` (stale) | Keep all except the guide (Remove?) |
| `.venv/` | (~370 MB) | Local Python 3.12 environment with streamlit, pandas, openpyxl, PyYAML, altair, numpy | Ignored by git. Recreate rather than move |
| `.pod/` | 1 | Local tool permissions (`settings.local.json`) | Ignored by git. See P19 |
| `src/` | 41 | Core Python modules (table in section 8.1) | Keep |
| `scripts/` | 13 | Entry points: experiments, evaluation, website (table in section 8.2) | Keep. `evaluate_recovery.py` is an orphan (P21) |
| `tests/` | 33 | 222 offline tests (5,280 lines in `src`, 3,087 in `tests`) | Keep |
| `deploy/` | 5 | kind config, KWOK node manifests and initialization, recovery policy, taint execution policy | Keep. Commit `taint-execution-policy.json` (untracked) |
| `scenarios/v1/` | 10 | v1 manifests, catalog, taint setup/teardown scripts | Keep (`config.py` reads the catalog) |
| `scenarios/v2/` | 37 | v2 manifests, setup and teardown scripts | Keep |
| `data/` | 560 | Datasets (section 5). 14 MB `external/` (gitignored), 13 MB `raw/`, 2.8 MB `v2/` | Keep. External is reference-only |
| `dataset/` | 9 | Packaged copy with README, INDEX, SOURCES, data dictionary, xlsx workbook | Keep one copy. Duplicates `data/` (see 9.4) |
| `results/` | 25 | Derived results: confusion matrices, scores, v3 metrics, timing report | Keep |
| `outputs/` | 669 | Ignored, generated evidence: smoke runs, timing campaign, checkpoints, duplicated evaluation runs, site exports | Keep the evidence folders. Prune duplicates (9.3) |
| `logs/` | 57 | Development logs (`development/`), batch logs (`batch_runs/`), external-data extraction logs | Archive |
| `archive/` | 11 | Superseded code (`run_scenario_v1.py`), old UI backup, early timing trials, a backup CSV | Archive. Keep the backup CSV |
| `examples/` | 5 | Hand-written Kubernetes manifests from the early exploration phase. No code reads them | Archive |
| `docs/` | 17 | Design notes, audits, integrity hashes, policy notes | Consolidate (section 12) |
| `review/` | 5 | Materials from the 24–25 Nov presentation: runbook, 655-file inventory, cleanup decisions, demo script | Remove? (stale, `demo.sh` has absolute paths) |
| `dashboard/` | 5 | Legacy Streamlit app and live-demo page. `dashboard/review/` is the **current** website | Keep `review/`. Remove or archive the rest |
| `dashboard_prototype/` | 2 | Earlier Streamlit prototype, duplicated by `dashboard/` | Remove? |
| `paper/` | 0 | Empty folder. Git does not track empty folders | Keep if a paper is planned; otherwise remove |
| `.git/` | - | 43 commits, 665 tracked files | Keep |

### 8.1 `src/` modules (41)

| Module | Role |
|---|---|
| `config.py` | Paths, schema, scenario catalog loader, four timing constants (one unused, P14) |
| `execution_scope.py` | Explicit kubectl context and namespace; blocks overrides |
| `kube.py` | Scoped kubectl wrapper with timeouts |
| `experiment_lock.py` | Non-blocking `flock` for the experiment lock |
| `experiment_session.py` | Owned experiment lifecycle, durable journal, `launch()` pause gate, fault-script parser |
| `runner_history.py` | Validates prior runs before a runner resumes |
| `run_scenario.py` | Runs one v1 scenario; records evidence (legacy, paused) |
| `run_batch.py` | Runs the catalog for N rounds, stops on failure (legacy, paused) |
| `run_v2.py` | Runs the v2 plan with the frozen v1 runner (legacy, paused) |
| `run_default.py` | Runs non-gang v2 scenarios on the default scheduler (legacy, paused) |
| `baseline_detector.py` | Message-text baseline |
| `diagnoser.py` | Frozen rule-based diagnoser (v1 rules, v2 tested) |
| `score_diagnoser.py` | Strict scorer against separate truth |
| `preprocess_dataset.py` | Validates dataset and builds a clean events table (used by `make evaluate`) |
| `evaluation_diagnosis.py` | Evaluation adapters for v3; predictions never see ground truth |
| `diagnosis_workflow.py` | Structured diagnosis from observed evidence (recovery path) |
| `collect_recovery_evidence.py` | Read-only cluster observation, scoped to the context |
| `analyze_recovery_job.py` | Job placement analysis from evidence |
| `volcano_job_adapter.py` | Maps Volcano task replicas to observed pods |
| `node_eligibility.py` | Per-node checks: selectors, taints, tolerations |
| `group_placement.py` | Bounded search for placing a gang |
| `resource_accounting.py` | CPU, memory and pod-slot accounting, including DaemonSet overhead |
| `resource_quantities.py` | Exact conversion of Kubernetes quantities |
| `recovery_policy.py` | Loads and validates the policy (checks `mode` exists, not its value; P2) |
| `recovery_candidates.py` | Builds hypothetical simulated-node additions |
| `plan_node_additions.py` | Bounded offline planning of node additions |
| `simulate_recovery.py` | Offline simulation used by planner and tests |
| `recovery_orchestrator.py` | **Core loop**: propose, validate, execute one action, repeat, with budgets |
| `recovery_executor.py` | Journalled creation, guarded patches and deletes, cleanup |
| `recovery_session.py` | Serializes recovery with runners; `recovery_launch()` gate; nested-run allowlist |
| `recovery_timing.py` | Opt-in stage timing around the workflow |
| `validate_repair.py` | Revalidates a proposal against fresh evidence; never executes |
| `plan_owned_taint.py` | Offline single owned-taint proposal (older path) |
| `prepare_taint_repair.py` | Builds an exact guarded patch (older path, used only by `recover_owned_taint.py`) |
| `recover_owned_taint.py` | One-action taint workflow (older path, plan-only unless enabled) |
| `build_dataset.py` | One-shot: packages result files into `dataset/` |
| `build_workbook.py` | One-shot: builds `dataset/volcano_datasets.xlsx` (hardcoded results, P9) |
| `make_v2.py` | One-shot: generates v2 scenario files, truth and plan |
| `v2_gate.py` | Pre-run design check for v2 (no cluster) |
| `enrich_v1.py` | One-shot: adds draft recovery suggestions to v1 data (labelled "not validated") |
| `extract_pod_scheduling.py` | One-shot: extracts pod-scheduling defects from the external dataset |

### 8.2 `scripts/` (11 Python, 2 shell)

| File | Role | Makefile target |
|---|---|---|
| `project.sh` | Legacy runner entry (`all`, `demo`, `test`, `evaluate`, `check`) with pause gate | `make test`, `make evaluate`, legacy |
| `steps.sh` | Step-by-step legacy runner (`prepare`, `run`, `validate`, ...) with pause gate | legacy |
| `run_recovery_smoke.py` | Supervised, isolated connected-recovery experiment | `make recovery-review`, `make recovery-smoke` |
| `serve_review.py` | Builds and serves the review website | `make dashboard`, `make dashboard-build` |
| `evaluate_v3_preliminary.py` | Offline v3 evaluation | `make review-evaluate` |
| `summarize_recovery_timings.py` | Summarizes the timing campaign | `make timing-summary` |
| `run_timing_campaign.py` | Runs declared timing repetitions; stops on failure | none (documented in PRIORITY4) |
| `generate_v3_preliminary.py` | Generates the frozen synthetic v3 data | none (provenance, P20) |
| `verify_v3_model.py` | Independent exhaustive oracle for v3 placement | none (used by a test) |
| `live_cpu_recovery.py` | Older CPU-only demo (311 lines), supports `--execute` | none (older demo) |
| `live_taint_recovery.py` | Older taint-removal demo (244 lines) | none |
| `live_mixed_recovery.py` | Older CPU plus taint demo (285 lines) | none |
| `evaluate_recovery.py` | Repeats the three older demos (222 lines) | none (orphan, P21) |

### 8.3 `tests/` (33 files, 222 tests)

Grouped by what they check:
- **Scope and safety**: `test_execution_scope`, `test_kube_execution_scope`, `test_experiment_session`,
  `test_experiment_process_lock`, `test_session_lock_integration`, `test_session_failure_evidence`,
  `test_runner_resume_safety`, `test_runner_history_validation`, `test_collector_scope_integration`,
  `test_default_fail_stop`, `test_v2_fail_stop`, `test_v2_failure_marker`, `test_taint_lifecycle`.
- **Recovery logic**: `test_connected_recovery`, `test_recovery_workflow`, `test_recovery_executor`,
  `test_recovery_evidence`, `test_recovery_session`, `test_recovery_candidates`,
  `test_recovery_timing`, `test_simulate_recovery`, `test_analyze_recovery_job`.
- **Placement and accounting**: `test_node_eligibility`, `test_node_admission_defaults`,
  `test_group_placement`, `test_resource_accounting`, `test_resource_accounting_runtime`,
  `test_resource_quantities`, `test_volcano_job_adapter`.
- **Scoring and evaluation**: `test_score_diagnoser`, `test_v3_oracle`, `test_framework`,
  `test_review_site`.

Not covered by a dedicated test: `diagnoser.py` (P16). `test_score_diagnoser.py` tests the scorer.

---

## 9. Repository hygiene observations

1. **Untracked code.** 121 files are not in git. This includes the connected-recovery engine
   (`src/recovery_orchestrator.py`, `src/recovery_executor.py`, `src/diagnosis_workflow.py`, ...),
   its tests, the v3 generator and the website. Four tracked files are modified. Until they are
   committed, the latest results cannot be reproduced from git alone.
2. **Evidence in an ignored folder.** `outputs/` is gitignored and holds the smoke and timing
   evidence. `results/` summarises it, but the raw evidence is not versioned. The recovery
   evaluation script checks SHA-256 of files in `outputs/`, so a fresh clone cannot run that check.
3. **Duplicated documentation.** About 27 Markdown and text documents overlap (section 12).
   Several contradict the code.
4. **Duplicated data.** `dataset/` duplicates `data/processed/` and `data/v2/`. `data/raw/` and
   `data/v2/raw/` hold the same per-run JSON files that the CSVs were built from.
5. **Small leftovers.** 72 `.pyc` files outside `.venv`, 2 `.DS_Store` files, 26 macOS `._*`
   metadata files (inside `data/external/`, which is gitignored).
6. **Duplicated outputs.** `outputs/` holds 5 `evaluate.*` folders with the same content, 2 `steps.*`
   folders, 3 `review-site-*` builds, 2 `demo.*` folders, several `priority1-*` smoke folders, and
   so on (section 8, row `outputs/`).

---

## 10. Hardcoded values (complete inventory)

### 10.1 Cluster identity, labels and images

| Value | Where (file:line) | Risk |
|---|---|---|
| Context `kind-volcano-project` | `src/recovery_session.py:18`; `src/recovery_policy.py:50`; `src/collect_recovery_evidence.py:11`; `scripts/live_cpu_recovery.py:27`; `scripts/generate_v3_preliminary.py:106`; `scripts/run_timing_campaign.py:46,51,60`; `deploy/recovery-policy.json:3`; `deploy/taint-execution-policy.json:4`; plus 8 test files | Medium. The smoke path reads the policy value, but several other paths hardcode it (P11) |
| Namespaces `volcano-system`, `kube-system` | `scripts/project.sh:34,36`; `scripts/run_timing_campaign.py:50-51` | Low. Standard Volcano and KWOK namespaces |
| Scheduler name `volcano` | `src/config.py:23` | Low |
| KWOK annotation `kwok.x-k8s.io/node=fake` and taint `fake:NoSchedule` | `deploy/kwok-nodes.yaml`; `deploy/recovery-policy.json:47-48`; `src/recovery_policy.py:84`; `src/recovery_candidates.py:88`; `src/recovery_orchestrator.py:80`; `src/experiment_session.py:164`; `src/recovery_executor.py:56`; `src/plan_owned_taint.py:62`; `scripts/run_recovery_smoke.py:60`; `scripts/live_*.py`; `scripts/evaluate_recovery.py:44`; `scripts/generate_v3_preliminary.py:31,67` | Medium. Changing the KWOK convention breaks safety checks in many places |
| Pool label `experiments.volcano-project/pool` | `src/experiment_session.py:159,187,203,218` | Low |
| Recovery label `recovery.volcano-project/experiment` | `deploy/recovery-policy.json`; `src/recovery_orchestrator.py` `RUN_LABEL` | Low |
| Image `registry.k8s.io/pause:3.10` | `scripts/run_recovery_smoke.py:93`; `scripts/live_cpu_recovery.py:172`; `scripts/live_taint_recovery.py:129`; `scripts/live_mixed_recovery.py:123`; `src/make_v2.py:90`; `examples/*`; `scenarios/*` | Low. Pin consistently |
| kind node image digest | `deploy/kind-volcano.yaml:6,8` | Low. Good: pinned by digest |
| Simulated node capacity `4 CPU / 8Gi / 110 pods` | `scripts/run_recovery_smoke.py:58`; `scripts/evaluate_recovery.py`; `scripts/live_cpu_recovery.py:122` | Medium. Expected baseline in several checks |
| Node architecture label `arm64` | `scripts/evaluate_recovery.py:46` | Low. Label only |
| Workload sizes (16 CPU / 32Mi, 16Gi, 5-replica gang, 1 CPU) | `scripts/run_recovery_smoke.py:83-85`; `scripts/live_cpu_recovery.py:173` | Low. Intentional fixture values |

### 10.2 Timing and budgets

| Value | Where | Why it matters |
|---|---|---|
| `DEFAULT_WAIT_SECONDS = 20`, `KUBECTL_TIMEOUT_SECONDS = 30`, `CLEANUP_TIMEOUT_SECONDS = 45` (unused), `POLL_INTERVAL_SECONDS = 1` | `src/config.py:24-27` | Changing these changes results (see `PROJECT_REVIEW_GUIDE.md` section 0) |
| `--wait 45` (v2) | `src/run_v2.py:49` | Different window from v1 (20 s) and default (40 s): unfair timing comparison |
| `--wait 40` (default), early stop 10 s after first failure | `src/run_default.py:84` and `observe()` | Same |
| `--wait 20`, `--rounds 1`, `--max-failures 1` | `scripts/project.sh:58`; `scripts/steps.sh` (run step) | Smoke settings |
| Rollout timeouts 20 s, request timeouts 10 s | `scripts/project.sh:31-36` | Fixed |
| Recovery executor: 60 s deadline per resource deletion (line 171), 90 s garbage-collection wait for node-bound pods (line 194), 20 s kubectl timeout, `sleep(1)`, `sleep(.2)` | `src/recovery_executor.py:35,100,153,156,171,190,194,201,204` | Cleanup dominates the timing (P8) |
| Collector: 20 s request timeout | `src/collect_recovery_evidence.py:26,31` | Fixed |
| Smoke: 120 s setup deadline; 2 s and 4 s sleeps | `scripts/run_recovery_smoke.py`; `scripts/live_cpu_recovery.py:75,179,229` (4 s "settle") | The 4 s sleep is a fixed delay, not a readiness check |
| Live demo sleeps 2 s | `scripts/live_taint_recovery.py:134`; `scripts/live_mixed_recovery.py:128,179` | Fixed delays |
| Policy limits: 3 nodes; 32 CPU and 128 GiB per node; 96 CPU and 384 GiB total; 6 actions; 30 s observation; 300 s recovery; 100 candidate plans; 10 s planning | `deploy/recovery-policy.json` | Explicit and checked. Good |
| Analysis caps: 10 000 states; 1 000 examined | `src/analyze_recovery_job.py:110,119` | Stops the search early. Not documented |
| Placement search: 10 000 states; 64 pods max; 2.0 s | `src/group_placement.py:13,17` | Limits gang size to 64 pods |
| Toleration `tolerationSeconds == 300` | `src/node_eligibility.py:82` | Hardcodes the Kubernetes default for one taint type |
| Observation freshness | `src/recovery_orchestrator.py` `fresh()` uses `observation_timeout_seconds` | Good: from policy |

### 10.3 Diagnoser rules and message text

| Rule | Where | Limitation |
|---|---|---|
| Exact Volcano/Kubernetes wording: `Insufficient cpu`, `node(s) didn't match`, `untolerated taint`, `0/N nodes are ...` | `src/diagnoser.py:25-46` (parse_event); `src/baseline_detector.py:19` (MESSAGE_RULES) | Breaks silently if Volcano or Kubernetes change wording (P7) |
| Selector mismatch counts only if **all** nodes report it (`k < n` is dropped) | `src/diagnoser.py:70` | Assumes the cluster layout (P7) |
| Taint counts only if more than one node reports it (`k <= 1` is dropped) | `src/diagnoser.py:72` | Assumes one control-plane taint (P7) |
| Any job with `minAvailable > 1` becomes `gang_min_available` | `src/diagnoser.py:78-79` | A wrong selector in a 4-replica job would be labelled "gang" (audit issue 3) |
| "No pods and no message" becomes `exceeds_cluster_capacity` | `src/diagnoser.py:61-64` | Infers a cause from missing evidence (audit issue 2) |
| Healthy label `healthy` and error label `error` | `src/diagnoser.py:57-59` | Fine |

### 10.4 Result numbers and paths

| Value | Where | Risk |
|---|---|---|
| Hand-typed results: `210`, `150`, `71.4%`, `115`, `100`, `96%`, `83%`, `45`, `65%` | `src/build_workbook.py:121-128` | Medium (P9). Will not update if results change |
| Absolute path `/Users/pavanipasupuleti/volcano-project` | `review/demo.sh:3` | Low. Breaks on any other machine (P17) |
| `/private/tmp` demo folder | `review/demo.sh:11` | Low |
| `/tmp` in usage examples | `src/run_v2.py:3`, `src/run_default.py:5`, `src/build_dataset.py:4` | Documentation only |
| Port `8599`, host `127.0.0.1` | `scripts/serve_review.py:53,69` | Fine (configurable with `PORT=`) |
| Scenario list `healthy-01 cpu-shortage-01 cluster-capacity-01 gang-unsat-01` | `scripts/project.sh:60` | Fixed subset |
| Recovery case list | `scripts/run_recovery_smoke.py:27` | Fixed |
| Experiment name prefix `recovery-`, `smoke-`, 12 hex characters | `scripts/run_recovery_smoke.py` | Fine |

No passwords, tokens, keys or IP addresses were found in project source. The only matches were
service-account mount paths in archived JSON and Python's `secrets` module.

---

## 11. Problems found (highest impact first)

Severity: **High** = could cause a wrong result, unsafe action or loss of work.
**Medium** = weakens a claim or makes the project hard to reproduce.
**Low** = cleanliness or documentation.

**P1 (High). Pause marker: "resume" is backwards, and the read-only check is blocked.**
`LIVE_EXPERIMENTS_PAUSED` is required by `run_recovery_smoke.py:35` (the smoke command refuses
to run without it), while `experiment_session.py:234`, `recovery_session.py:24`,
`recover_owned_taint.py:115` and the legacy runners refuse to run with it. So deleting the file
(the natural "resume" step) disables the supervised smoke and enables the legacy runners, which
create unbounded resources. `scripts/project.sh:15-17` also blocks `check`, which is a read-only
readiness check. Confirmed by running `make check`: it stops with "Live experiments are paused."
*Fix:* split into two explicit flags. One gates legacy runners, one gates the supervised smoke.
Allow `check` while paused.

**P2 (High). `mode: plan_only` is never enforced.** `deploy/recovery-policy.json:4` sets
`"mode": "plan_only"`, and `recovery_policy.py:37,51` checks only that the key exists. Nothing
reads its value before execution. `recovery_orchestrator.run(... execute=True)` mutates the
cluster whatever the mode says. The name suggests a safety control that does not operate.
*Fix:* either enforce it (the executor refuses unless the mode is `execute_owned_experiment`) or
remove it.

**P3 (High). Most of the current work is not committed.** 121 untracked files, 4 modified tracked
files (section 9). The connected-recovery engine and the v3 website exist only on this disk.
*Fix:* back up the working tree, then commit on this branch after your approval.

**P4 (High). Not reproducible from a clean machine.** No `requirements.txt` or `pyproject.toml`.
Third-party imports are streamlit, pandas, openpyxl and PyYAML (`run_scenario.py` needs PyYAML,
so the legacy runner cannot run without it). Versions are recorded in `environment.json`, but
there is no Volcano or KWOK install script. The README says this is pending.
*Fix:* pin requirements from `.venv`; add an install script for kind, Volcano v1.15.3 and KWOK v0.7.0.

**P5 (Medium). Latency has 1-second resolution.** `src/run_scenario.py:142-150` takes
`PodScheduled.lastTransitionTime` minus `creationTimestamp`. Both are second-resolution RFC 3339
timestamps. All 10 scheduled v2 runs show `api_timestamp_latency_s = 1.0` (verified today). The
`wall_clock_to_assignment_s` column (1.3–2.5 s) mostly measures `kubectl` start-up.
*Fix:* do not present `api_timestamp_latency_s` as a result. Use a watch with local monotonic
timestamps for new measurements.

**P6 (Medium). v1 accuracy is in-sample.** v1 micro-F1 1.00 was measured on the set the diagnoser's
rules came from. The honest held-out number is v2: micro-F1 0.902. Also, v2 was scored once after
the diagnoser was frozen, which is good. Present the v1 result as development fit.

**P7 (Medium). The diagnoser depends on this cluster's layout and on message wording.**
Rules at `src/diagnoser.py:70,72,78` and `61-64` (section 10.3). The default-scheduler comparison
(45/69) is low partly because of these rules. The audit's view is that this is a diagnoser
limitation, not a weakness of the default scheduler. Document it that way, or release a v2
diagnoser and score it on new data.

**P8 (Medium). Timing headlines leave out cleanup.** Median cleanup is 112.9 s against a median
workflow of 2.81 s, and the campaign has only 3 runs. Any panel claim of "about 3 seconds" must
also say the full experiment takes about 2 minutes.

**P9 (Medium). Hand-typed results in the workbook.** `src/build_workbook.py:121-128` contains
typed numbers, not computed ones. They are correct today (checked against recomputed values) but
will not update.
*Fix:* compute them from `results/`.

**P10 (Medium). Duplicated live logic.** `live_cpu_recovery.py` (311 lines), `live_mixed_recovery.py`
(285), `live_taint_recovery.py` (244), `run_recovery_smoke.py` (139) and `evaluate_recovery.py`
(222) each contain their own fixtures, waits and patches. The new executor already does this work.
Fixed sleeps (`live_cpu_recovery.py:229` `sleep(4)`) stand in for readiness checks.
*Fix:* move the remaining logic into `recovery_executor.py`, then retire the old scripts (section 12).

**P11 (Medium). Cluster context is hardcoded in about 17 places.** The smoke path reads it from
the policy. Other paths hardcode it (section 10.1). If the cluster name changes, some paths fail
closed and others may be harder to find.
*Fix:* read it from one place (the policy or `config.py`).

**P12 (Medium). Reproducibility of the research record.** Smoke and timing evidence lives in
`outputs/` (ignored by git). `docs/integrity/` and `dataset/SOURCES.txt` hash only the v1/v2 data.
*Fix:* copy the evidence that supports each claim into a versioned results folder.

**P13 (Low). Stale documentation.** `PROJECT_REVIEW_GUIDE.md` (25 Nov) says recovery is
"NOT implemented" and was written for an earlier stage. `docs/PROJECT_COMPLETE_GUIDE.md` says
recovery is "not done". `dashboard/app.py:170-172` says diagnoser, recovery and default comparison
are "Not built yet". `review/` describes a 655-file inventory from 24 Nov. The README and the
design notes are current.

**P14 (Low). Dead configuration.** `CLEANUP_TIMEOUT_SECONDS` (`src/config.py:26`) is defined but
not used anywhere.

**P15 (Low). Old scripts are not in the Makefile.** `live_*` scripts and `evaluate_recovery.py`
run only by hand. The README mentions them as "paused", which is correct.

**P16 (Low). No dedicated test for the diagnoser.** `diagnoser.py` is the main research
contribution. The scorer has tests; the diagnoser's rules do not have their own test file.

**P17 (Low). Absolute user path in a script.** `review/demo.sh:3` hardcodes
`/Users/pavanipasupuleti/volcano-project`.

**P18 (Low). Live demo page deletes data on one click.** `dashboard/pages/1_Live_demo.py:115-118`
deletes `data/live/live_runs.csv` and the raw JSON files when "Reset live results" is clicked.
There is no confirmation step.

**P19 (Low). Broad local tool permissions.** `.pod/settings.local.json` allows
`Bash(.venv/bin/python -)` (runs Python from stdin) and `Bash(kubectl config *)`. The file is
gitignored and local, but it is wider than this project needs.

**P20 (Info). Provenance-only script.** `scripts/generate_v3_preliminary.py` is not called by the
Makefile. It generated the frozen v3 data, so keep it.

**P21 (Low). Orphan script.** `scripts/evaluate_recovery.py` is not in the Makefile. It repeats the
three older demos and checks hashes of ignored files. Retire it once the connected path covers
its checks.

**P23 (Medium). Unexpected smoke outcomes are disclosed but not explained.** Three of the ten smoke
records ended unexpectedly (section 6.4): two guarded-patch failures and one generic refusal on a
case that should have been repaired. `PRIORITY2_ACCEPTANCE.md` lists them. The reasons were not
traced to a root cause. Before presenting "recovery works", either explain these three runs or
present them alongside the successes.

**P22 (Low). Taint-removal bounded permission is off.** `deploy/taint-execution-policy.json` is
untracked and set to `"enabled": false`. That keeps the older `recover_owned_taint.py --execute`
path blocked. Commit it, because it is a safety gate.

### What the code does well (verified)

- Every kubectl call goes through an explicit context and namespace. Overrides are refused.
- The fault scripts are parsed and replaced with scoped commands. The raw `kubectl taint nodes --all`
  lines are never executed by the session.
- Recovery plans are built only from observations, policy and ownership records. Each action is
  re-validated against fresh evidence before it runs.
- Action count, node count, CPU and memory have cumulative budgets.
- Failed runs keep their journal. Cleanup is verified separately.
- The website reads saved results and never contacts the cluster.

---

## 12. Documents, scripts and files that are not needed

Nothing has been deleted. These are recommendations for you to confirm.

### 12.1 Documents: replace with this one

| Document | Date | Problem | Recommendation |
|---|---|---|---|
| `PROJECT_REVIEW_GUIDE.md` | 25 Nov | Says recovery is not implemented; has its own inventory | Remove after this report is accepted |
| `docs/PROJECT_COMPLETE_GUIDE.md` | 17–24 Nov | Says recovery is not done; overlaps with this report | Remove |
| `docs/audits/FULL_PROJECT_AUDIT_2026-12-02.md` | 2 Dec | Its issues are partly fixed; untracked; very long | Archive. Its problem list is folded into section 11 |
| `docs/audits/review_report.md` | 17 Nov | Older review | Archive |
| `docs/audits/v2_label_audit.md` | 4 Nov | Short label audit | Keep as evidence, or fold in |
| `docs/audits/PRIORITY2_ACCEPTANCE.md`, `PRIORITY3_PRELIMINARY.md`, `PRIORITY4_PRELIMINARY.md` | 4 Dec | Acceptance notes for each stage; overlap | Keep one per claim, or fold in |
| `docs/design/v2_feasibility_A_B_C2.txt`, `v2_feasibility_B2_C.txt`, `v2_matrix.md`, `primary_cause_rule.md` | Nov | Design history | Archive |
| `docs/design/project-layout.md`, `connected-recovery.md`, `docs/recovery-policy.md`, `docs/kwok-networking.md` | Nov–Dec | Current technical notes | Keep, or merge into this report |
| `review/` (4 documents and `demo.sh`, `SAFE_CLEANUP_CANDIDATES.txt`) | 24 Nov | Presentation prep from 24–25 Nov; stale inventory (193 KB) | Remove or archive |
| `dataset/README.md`, `dataset/INDEX.md` | 17 Nov | Overlaps with the data dictionary | Keep the data dictionary and SOURCES; remove the others |

### 12.2 Code and scripts

| Item | Why it is not needed for the current workflow | Recommendation |
|---|---|---|
| `dashboard/app.py`, `dashboard/pages/1_Live_demo.py` | Legacy Streamlit interface; not launched by `make dashboard`; says "Not built yet" | Archive |
| `dashboard_prototype/` (2 files) | Earlier prototype | Archive |
| `src/recover_owned_taint.py`, `src/prepare_taint_repair.py`, `src/plan_owned_taint.py` | Older one-action taint path, superseded by `recovery_orchestrator.py`. Still used by `live_taint_recovery.py` and a test | Retire after `live_taint_recovery.py` is retired |
| `scripts/live_cpu_recovery.py`, `live_taint_recovery.py`, `live_mixed_recovery.py`, `scripts/evaluate_recovery.py` | Older demos, superseded by `run_recovery_smoke.py`. `recovery_session.py` still lists them as allowed nested runs | Keep until their evidence is archived, then retire (P10, P21) |
| `src/build_dataset.py`, `src/make_v2.py`, `src/v2_gate.py`, `src/enrich_v1.py`, `src/extract_pod_scheduling.py` | One-shot generators. Needed only to reproduce the dataset, not to run the project | Keep for provenance; mark as one-shot |
| `src/build_workbook.py` | One-shot builder for the Excel workbook; hardcoded results (P9) | Keep until it computes its numbers |
| `CLEANUP_TIMEOUT_SECONDS` in `src/config.py:26` | Unused | Remove (P14) |
| `examples/` (5 YAML files) | Early hand-written manifests; no code reads them | Archive |
| `archive/` (11 files) | Superseded code, early trial data, UI backup | Move out of the repo. Keep `v2_runs_backup_before_rerun.csv` |
| `logs/` (57 files) | Development and batch logs | Archive |
| `paper/` (empty) | No manuscript | Remove, or keep if a paper is planned |
| `review/demo.sh` | Absolute user path (P17) | Remove with `review/` |

### 12.3 Generated files (`outputs/`, gitignored)

| Group | Count | Recommendation |
|---|---:|---|
| `evaluate.*` (5 folders, same content) | 5 | Keep one (the most recent) |
| `steps.*` (2 folders) | 2 | Keep one, or remove |
| `review-site-*` (3 builds) | 3 | Remove (rebuild with `make dashboard-build`) |
| `review-evaluation.*`, `timing-summary.*`, `recovery-evaluation-*` | ~6 | Keep the latest of each; remove the rest |
| `demo.*`, `all.*`, `healthy-check.*`, `kwok-setup.*`, `network-backup.*`, `job-evidence.*` | ~8 | Old tests and setup. Remove after checking nothing cites them |
| `priority1-*` smoke folders | 5 | Early smoke runs. Archive if cited |
| `connected-smoke-*`, `live-*-recovery-*`, `priority2-*`, `priority4-*`, `audit-backups/`, `experiment-safety/` | ~40 | **Keep.** These are the recovery evidence |
| `dashboard_demo/`, `v3-after-timing-check/` | 2 | Remove after checking |

Do not delete any evidence folder until the claims that cite it are rewritten, or it is copied
to a versioned location.

### 12.4 Other

| Item | Size | Recommendation |
|---|---|---|
| `.venv/` | ~370 MB | Ignored. Recreate with `pip install` when needed |
| `__pycache__/` (72 `.pyc`) | small | Delete. Regenerated automatically |
| `.DS_Store` (2) and `._*` (26), inside `data/external/` | small | Delete. macOS metadata |
| `data/external/` | 14 MB | Keep as reference, or move to a reference folder. Not the project's own data |
| `dataset/` | 244 KB | Keep as the handover package, or drop in favor of `data/` |
| `LIVE_EXPERIMENTS_PAUSED` | 1 line | **Keep**, but see P1 |

---

## 13. Git state

- Branch `codex/audit-fixes`, HEAD `c162bb0` (2026-12-03), 43 commits.
- Tags: `v1-frozen`, `v2-design-frozen`, `v2-scored`, `diagnoser-frozen`, `dataset-structured`, `pre-next-phase`.
- Tracked files: 665. Modified tracked files: 4 (`Makefile`, `README.md`,
  `scripts/live_taint_recovery.py`, `src/collect_recovery_evidence.py`). Untracked: 121 before this
report was written; 122 now, counting `docs/FULL_PROJECT_REPORT.md` itself.
- Staged: none.

The tags let you check the frozen versions. `diagnoser-frozen` is the commit whose rules were
fixed before v2 was run.

---

## 14. What is needed to run things

| Task | Needs | Cluster changes? |
|---|---|---|
| Read the report and the website | Python 3.12, `make dashboard` (standard library only for the server) | No |
| Offline tests | Python 3.12 (`make test`) | No |
| Recompute historical scores | `make evaluate` (uses the project `.venv` interpreter) | No |
| Rebuild the v3 evaluation | `make review-evaluate` | No |
| Rebuild the timing tables | `make timing-summary` | No |
| Preview the connected recovery plan | `make recovery-review CASE=mixed` | No |
| Run the connected recovery smoke test | Docker Desktop, kind cluster `volcano-project`, Volcano v1.15.3, KWOK v0.7.0, pause marker present | **Yes**, in the dedicated test namespace only |
| Legacy experiments | Blocked while the pause marker exists (P1) | Yes, if unpaused |

Commands that change the cluster all require the explicit `--execute` flag or the `recovery-smoke`
target. None runs by default.

---

## 15. Checks run for this report

| Check | Result |
|---|---|
| `make test` (unittest discover) | 222 tests, OK |
| `make evaluate` | Completed; output `outputs/evaluate.HhQjBE/` |
| `make review-evaluate` | Completed; output `outputs/review-evaluation.QvSlSr/` |
| `make timing-summary` | Completed; 3 runs, medians as in 6.3 |
| `make dashboard-build` | Completed; site built in `outputs/review-site-*/` |
| `make recovery-review CASE=mixed` | Preview only; no cluster calls |
| `make check` | Blocked by the pause marker (P1) |
| SHA-256 of `data/processed/runs.csv` | Matches `docs/integrity/runs_v1_sha256.txt` and `dataset/SOURCES.txt` |
| Unreferenced Python modules | Only `scripts/generate_v3_preliminary.py` (kept, P20) |
| Third-party imports | streamlit, pandas, openpyxl, yaml |
| Hardcoded-value scan | Section 10 |
| Secrets scan | No credentials found |
| Git status and history | Section 13 |

Side effects of these checks: each `make` target that writes output created a new folder under
`outputs/` (for example `evaluate.HhQjBE/`, `review-evaluation.QvSlSr/`, `timing-summary.*/` and
`review-site-*/`). No file in `results/`, `data/` or git was changed by these checks.

Not checked:
- No cluster commands were run (no `--execute`, no `make check`, no `kubectl` calls). The live
  behaviour is taken from recorded results and code, not re-run today.
- The 36 external PDFs and 8 spreadsheets were not read.
- Every line of every module was not reviewed. The core safety and recovery modules were read in
  full. The rest was checked by search, docstring, reference trace and by running it.
- The audit of 2 Dec (`docs/audits/FULL_PROJECT_AUDIT_2026-12-02.md`) was used only as a checklist.
  Each claim it makes was re-checked where stated.

---

## 16. Recommended next steps (in order)

1. **Protect the work.** Back up the whole folder, then commit the untracked code on this branch
   after your approval. Commit `deploy/taint-execution-policy.json` too.
2. **Fix the pause logic (P1).** Two flags: one for legacy runners, one for the supervised smoke.
   Allow `make check` while paused.
3. **Enforce or remove `mode` (P2).** Make the executor check it.
4. **Make it reproducible (P4, P12).** Add `requirements.txt` from `.venv`. Add a kind/Volcano/KWOK
   install script with the recorded versions. Copy the evidence behind each claim into a versioned
   folder.
5. **Correct the claims (P5, P6, P8).** Drop the latency claim based on `api_timestamp_latency_s`.
   Label v1 as in-sample. Report cleanup time next to workflow time.
6. **Compute, do not type (P9).** Build the workbook numbers from `results/`.
7. **Centralize the context (P11) and remove dead config (P14).**
8. **Consolidate documents (section 12.1).** One report, one README, the technical design notes.
   Move the rest to `archive/`.
9. **Retire the older live scripts (P10, P15, P21)** after their evidence is archived.
10. **Research next steps** (from the existing audit, still valid): a held-out evaluation of the
    recovery decisions with negative cases; memory, selector and gang live trials; affinity and
    anti-affinity rules (not supported); a diagnoser v2 that does not depend on cluster layout,
    scored once on new data.

---

*Prepared from the repository state on 2026-12-04. Re-run section 15 after any change.*
