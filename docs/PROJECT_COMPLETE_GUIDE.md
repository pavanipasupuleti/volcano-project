> Historical document. Dashboard and recovery instructions below describe an earlier version. Use the repository README and `docs/design/project-layout.md` for the current single Streamlit application.

# Volcano Project: Complete Guide

Written 2026-11-17 from the repository contents (files, CSVs, git history). Numbers in the
results sections were re-computed from the CSVs on that day with the project's own scorers.

---

## 1. What the project is trying to do

Kubernetes places every pod on a node using a **scheduler**. When a pod cannot be placed it stays
`Pending` and the scheduler writes a long, hard-to-read message. This project uses **Volcano**
(a batch scheduler for Kubernetes that supports *gang scheduling*: all pods of a group start
together or not at all) and tries to:

1. **Detect** that a scheduling problem happened,
2. **Diagnose** the real cause (CPU, memory, label, taint, gang, cluster too small, several at once),
3. **Recover** by suggesting or applying a fix (so far only *draft ideas*, not implemented or validated).

To measure this fairly the project first builds a **labelled dataset**. Each problem is created on
purpose (fault injection), the scheduler's messages are recorded, and the injected cause is kept as the
answer key. A diagnoser then reads only the messages and is scored against the key.

Status: detection and diagnosis are built and scored. Recovery and the paper (`paper/` is empty) are not done.

## 2. The test cluster

| Part | Detail |
|---|---|
| Kind cluster | 1 control-plane + 1 worker (real, `deploy/kind-volcano.yaml`) |
| KWOK nodes | 3 simulated nodes `kwok-node-0..2`, each 4 CPU / 8Gi / 110 pods, label `type=kwok`, taint `kwok.x-k8s.io/node=fake:NoSchedule` (`deploy/kwok-nodes.yaml`) |
| Schedulers | Volcano (`schedulerName: volcano`, main experiments) and the Kubernetes default scheduler (comparison) |
| Workload | Tiny `registry.k8s.io/pause:3.10` container, so only scheduling is tested |

Because `kindnet` and `kube-proxy` request 100m CPU per node, each KWOK node has about **3.9 CPU** usable
(this caused the v2 healthy-4-pod problem, section 6.4). Volcano and KWOK installation manifests are
**not** in the repository.

## 3. Timeline (from git history)

| Step | Commit | Work |
|---|---|---|
| 2 | Kind cluster | Created cluster, observed default scheduler (`examples/default-scheduler`) |
| 3 | Volcano install | Gang vs default comparison (`examples/gang-scheduling`) |
| 4 | KWOK | Simulated nodes so Volcano schedules onto "large" nodes on a laptop (`examples/simulated-nodes`) |
| 5 | Runner | `run_scenario.py`, first two dataset rows |
| 6 | Scenarios | 6 faults + healthy; memory split into `insufficient_memory` (12Gi) and `exceeds_cluster_capacity` (64Gi) |
| 7 | Full batch | 7 scenarios x 30 rounds = **210 runs** (v1), timing fixes |
| 8 | Baseline | Message-text detector, 150/210 = 0.714 |
| 9 | Refactor | One scenario catalog, UID-scoped events, tests, review (`docs/audits/review_report.md`) |
| - | Freeze v1 | Evidence/truth split, hash of `runs.csv`, dashboard + live demo |
| - | External data | Extracted the 12 "Pod Scheduling" defects from a published Kubernetes defect dataset |
| - | v2 design | Feasibility tests, matrix, generator, gate, plan (before running) |
| - | Diagnoser | Rule-based diagnoser **frozen and tagged** before v2 was run |
| - | v2 run | 120 Volcano runs scored **once**; label audit afterwards |
| - | Default scheduler | 69 runs on the default scheduler scored with the same frozen diagnoser |
| - | Packaging | `dataset/` built from existing results (uncommitted at the time of writing) |

## 4. The datasets

| Dataset | Role | Scheduler | Runs | Files |
|---|---|---|---|---|
| **v1** | development set | Volcano | 210 (7 causes x 30) | `data/processed/runs.csv`, `v1_evidence.csv`, `v1_truth.csv`, `run_events.csv`, `data/raw/*.json` |
| **v2** | held-out test set | Volcano | 120 (8 classes x 15) | `data/v2/v2_runs.csv`, `v2_truth.csv`, `v2_plan.csv`, `data/v2/raw/*.json` |
| **v2_default** | comparison | default k8s | 69 | `data/v2/default_runs.csv`, `data/v2/default_raw/*.json` |
| **live** | dashboard demo runs | Volcano | 17 | `data/live/live_runs.csv`, `data/live/raw/` |
| **combined, packaged** | clean export | both | 399 | `dataset/` (runs, messages, labels, scenarios CSVs) |

### 4.1 Classes (causes)

| Class | Meaning |
|---|---|
| `healthy` | Control: pods fit and get scheduled |
| `insufficient_cpu` | Pod asks for more CPU than any node has |
| `insufficient_memory` | Pod asks for more memory than any single node, but not more than the whole cluster |
| `exceeds_cluster_capacity` | Memory request above the cluster total. Volcano **never creates the pod** (job stays `Pending`, no message at all) |
| `node_selector_mismatch` | `nodeSelector` label that no node has |
| `untolerated_taint` | Nodes carry a taint the pod does not tolerate (set by `*.setup.sh`, removed by `*.teardown.sh`) |
| `gang_min_available` | Gang (`minAvailable` = N) that cannot start all N pods together |
| `mixed_cause` | v2 only: two injected causes at once |

### 4.2 v1 scenarios (7, `scenarios/`)

| Scenario | Cause | Request |
|---|---|---|
| healthy-01 | healthy | 1 pod, 1 CPU |
| cpu-shortage-01 | insufficient_cpu | 1 pod, 16 CPU |
| memory-shortage-01 | insufficient_memory | 1 pod, 12Gi |
| cluster-capacity-01 | exceeds_cluster_capacity | 1 pod, 64Gi |
| selector-mismatch-01 | node_selector_mismatch | label `disktype=ssd` |
| taint-01 | untolerated_taint | all nodes tainted `injected/fault=true:NoSchedule` |
| gang-unsat-01 | gang_min_available | 8 pods x 3 CPU, `minAvailable: 8` |

### 4.3 v2 scenarios (27 scenarios, `scenarios/v2/`)

Designed so each class has at least 3 different parameter settings (checked by `src/v2_gate.py`).

| Class | Scenarios |
|---|---|
| healthy | 1 pod 500m; 2 pods 1 CPU; 4 pods 2 CPU (**flawed**, see 6.4) |
| insufficient_cpu | 5, 8, 12, 16 CPU |
| insufficient_memory | 9, 12, 20, 30 Gi |
| exceeds_cluster_capacity | 40, 48, 64, 128 Gi (39 Gi was admitted, 40 Gi was not) |
| node_selector_mismatch | `disktype=nvme`, `gpu=a100`, `zone=far-away` |
| untolerated_taint | taint keys `injected/fault`, `injected/maintenance`, `injected/dedicated` |
| gang_min_available | 4x3 CPU, 8x2 CPU, 16x1 CPU |
| mixed_cause | CPU + selector; memory + taint; selector + taint |

### 4.4 Column meanings

**`runs.csv` (v1/v2)**: `run_id`, `time_utc`, `scheduler`, `scenario`, `injected_cause` (answer key, scoring only),
`scheduled`, `wall_clock_to_assignment_s`, `api_timestamp_latency_s`, `pod_states`, `podgroup_phase`,
`podgroup_message`, `pod_event_message`, `run_error`, `cleanup_error`.

**`dataset/` package** (join key `dataset` + `run_id`): `runs.csv` (metadata), `messages.csv` (the only evidence a
diagnoser may read), `labels.csv` (answer key, kept separate on purpose), `scenarios.csv` (v2 settings plus a
*draft* `expected_recovery_draft`). `SOURCES.txt` records SHA-256 hashes of source files. See `dataset/DATA_DICTIONARY.md`.

**Raw JSON** (`data/raw`, `data/v2/raw`, ...): full kubectl evidence per run (job, pods, events). The v1 raw files
contain 8,730 stale events from earlier runs in 150 files; use `data/processed/run_events.csv` (540 clean events)
when you need events. Raw files were never rewritten.

## 5. How the system works

### 5.1 Experiment runner
- `src/run_scenario.py`: runs ONE scenario: setup script, `kubectl apply`, poll, capture job/pods/events (matched by pod UID), cleanup, teardown in `finally`. Stops on cleanup failure so a broken cluster never produces wrong data.
- `src/run_batch.py`: all scenarios for N rounds, serially within one invocation: nested round/scenario loops call `run_one(...)` synchronously. `src/run_v2.py`: the v2 plan with the same runner (resumable, refuses to touch v1 CSV).
- `src/run_default.py`: converts the Volcano job into plain Pods with no `schedulerName` and runs them on the default scheduler (3 runs per scenario; skips gang and the flawed 4-pod healthy scenario).
- `src/config.py`, `kube.py`: paths/settings and a kubectl wrapper.

### 5.2 Detectors
- **Baseline** (`baseline_detector.py`): looks for fixed phrases ("Insufficient cpu", "untolerated taint", ...) in the message text. Cannot handle a missing message or gang messages.
- **Diagnoser** (`diagnoser.py`, frozen before v2): rule-based; reads only `scheduled, pod_states, podgroup_phase, podgroup_message, pod_event_message, run_error` (never the answer key). Key rules:
  - scheduled -> `healthy`;
  - PodGroup `Pending`, no pods, no message -> `exceeds_cluster_capacity`;
  - `minAvailable > 1` -> `gang_min_available`;
  - otherwise parses `0/N nodes ...: k <reason>` counts. A selector mismatch counts only if it covers **all** nodes, a taint only if more than one node reports it (the 2 real Kind nodes and the control plane create "setup noise").
- Output: one primary cause and an explanation. Mixed-cause diagnosis remains a known limitation.

### 5.3 Scoring (`score_diagnoser.py`)
The answer key is read only here. Reports per-class *any-correct* (names at least one injected cause), *all-correct* (names every injected cause), confusion matrix, precision and recall.

### 5.4 Other pieces
- `src/build_dataset.py`: builds `dataset/` from existing results (re-runs nothing).
- `src/enrich_v1.py`: splits v1 into evidence/truth files; `preprocess_dataset.py`: validation and clean events table.
- `src/make_v2.py`, `v2_gate.py`: generate and sanity-check the v2 design without a cluster.
- `src/extract_pod_scheduling.py`: pulls the 12 "Pod Scheduling" records out of the external defect dataset.
- `dashboard/` (Streamlit): `app.py` (Overview, Dataset, Workflow, Base model, Status & limits) and `pages/1_Live_demo.py` (runs a scenario live and shows the baseline prediction). The README still says the dashboard is deferred; that is out of date.
- `tests/test_framework.py`: 11 unit tests, no cluster needed.

## 6. Results

### 6.1 Baseline on v1 (210 runs)
**150/210 = 71.4%.** Five classes (healthy, cpu, memory, selector, taint) 30/30. `exceeds_cluster_capacity` 0/30 (no message to read)
and `gang_min_available` 0/30 (predicted `unknown`). (`results/baseline_confusion.csv`)

### 6.2 Frozen diagnoser on v1 (development set)
**210/210 = 100%**, all classes precision and recall 1.00. This is the *development* set the rules were written from, so it shows the rules cover
what was seen, not how well they generalise. In v1 each class produced one single message pattern after normalisation (`results/v1_evidence_variants.csv`).

### 6.3 Frozen diagnoser on v2 (held-out test, 120 runs, scored once)

| Class | Runs | Any-correct | All-correct |
|---|---|---|---|
| exceeds_cluster_capacity | 15 | 100% | 100% |
| gang_min_available | 15 | 100% | 100% |
| healthy | 15 | 67% | 67% |
| insufficient_cpu | 15 | 100% | 100% |
| insufficient_memory | 15 | 100% | 100% |
| node_selector_mismatch | 15 | 100% | 100% |
| untolerated_taint | 15 | 100% | 100% |
| mixed_cause | 15 | 100% | **0%** |
| **Total** | 120 | **96% (115/120)** | **83% (100/120)** |

- The 5 "healthy" misses are all the infeasible 4-pod scenario (section 6.4).
- **Mixed causes:** the diagnoser always names exactly one of the two causes (5/5/5 across the three pairs) and never both. Volcano's message shows only the first failing reason, so the second cause is invisible in the text. Finding it needs a second step (checking the job spec against node labels, taints and capacity), which `docs/design/primary_cause_rule.md` proposes but is not built.

### 6.4 Label audit (written after scoring; scores not changed)
`v2-healthy-4pod-2cpu` never scheduled: each KWOK node has about 3.9 CPU free, so 2-CPU pods fit once per node (3 slots for 4 pods). The design gate assumed 4 CPU.
All other scenarios were re-checked against 3.9 CPU and are unaffected. Audited score excluding these 5 runs: **115/115 any-correct, 100/115 all-named**.
Fix for the next version: 4 pods x 1 CPU, and subtract 100m per node in the gate.

### 6.5 Baseline vs diagnoser on the 105 single-cause v2 runs
(`results/v2_single_cause_105.csv`, `v2_diag_105.csv`, `v2_baseline_confusion.csv`)

| | Correct | Note |
|---|---|---|
| Baseline | 70/105 = 66.7% | Fails `exceeds_cluster_capacity` (0/15), `gang_min_available` (0/15), and the 5 infeasible healthy runs |
| Diagnoser | 100/105 = 95.2% | 100/100 once the 5 infeasible runs are excluded |

The result matches v1: the baseline's two blind spots persist in unseen data and the diagnoser fixes them.

### 6.6 Default Kubernetes scheduler (69 runs, same frozen diagnoser)

| Class | Runs | Any-correct |
|---|---|---|
| healthy | 6 | 100% |
| insufficient_cpu | 12 | 100% |
| insufficient_memory | 12 | 100% |
| untolerated_taint | 9 | 100% |
| exceeds_cluster_capacity | 12 | **0%** (diagnosed as `insufficient_memory`) |
| node_selector_mismatch | 9 | **0%** (diagnosed `unknown`) |
| mixed_cause | 9 | 67% (6 of 9 named the taint) |
| **Total** | 69 | **65% (45/69)**, all-correct 57% |

Why: the default scheduler *does* create the pod, so an oversized memory request just reads "Insufficient memory". The "cluster too small" case is therefore a Volcano admission behaviour, not a general property. Its messages are phrased differently
("0/5 nodes are **available**", with 1 taint + 4 selector counts), and the diagnoser's setup-noise rule discards that selector signal.
Conclusion: the frozen diagnoser's rules are partly Volcano- and cluster-specific and do not transfer unchanged to the default scheduler.

### 6.7 Infrastructure failures
Two v2 runs hit API timeouts (`data/v2/v2_infra_failures.csv`, raw in `raw_infra_failures/`) and were re-run; the pre-rerun file is kept as `v2_runs_backup_before_rerun.csv`.
The runner stops on cleanup errors on purpose, and a KWOK controller can lose its pod watch after a cluster restart (fix: `kubectl -n kube-system rollout restart deploy/kwok-controller`).

## 7. External data (`data/external/`, git-ignored)
Public replication package on defects in Kubernetes configuration (Helm charts), 719 defect records with category, consequence and fix pattern.
Only **12** are "Pod Scheduling" defects (`pod_scheduling_defects.csv`; mostly missing tolerations, nodeSelector or affinity) and 26 others mention scheduling terms
(`scheduling_candidates.csv`). The folder also holds the original zip, extracted spreadsheets (`Categories`, `Consequences`, `Fixes`, `Tool-Evals`), 18 defect-report PDFs and the Con-Shifu tool code.
It is used for motivation and comparison of cause types, not as training or test data.

## 8. Complete file map

```
volcano-project/
├── README.md                     Original overview (covers steps 1-10 only; partly out of date)
├── cluster/                      kind-volcano.yaml, kwok-nodes.yaml
├── scenarios/                    v1: 7 job YAMLs, scenario_catalog.csv, taint-01 setup/teardown
├── experiments/                  01_default_scheduler, 02_gang_scheduling, 03_simulated_nodes (early manifests)
├── src/                    config, kube, run_scenario, run_batch, run_v2, run_default,
│                                 baseline_detector, diagnoser, score_diagnoser, preprocess_dataset,
│                                 enrich_v1, make_v2, v2_gate, build_dataset, extract_pod_scheduling
├── tests/test_framework.py       11 unit tests
├── dashboard/                    Streamlit app + Live demo page
├── data/
│   ├── raw/                      210 v1 raw JSON files
│   ├── processed/                runs.csv, v1_evidence.csv, v1_truth.csv, run_events.csv, node_capacity_snapshot.json
│   ├── v2/                       scenarios/ (27 YAML + taint scripts), v2_catalog/truth/plan/runs CSVs,
│   │                             raw/ (120), default_raw/ (69), default_runs.csv, infra-failure files
│   ├── live/                     live_runs.csv + 17 raw JSON from dashboard demos
│   ├── archive/prototype/        early checks: 12Gi memory test, timer tests, excluded rows
│   └── external/                 published Kubernetes defect dataset (git-ignored)
├── dataset/                      Packaged export: runs, messages, labels, scenarios CSVs + dictionary + SOURCES
├── results/                      baseline_confusion, v1_diag, v2_diag, v2_diag_105, v2_single_cause_105,
│                                 default_diag, v2_baseline_confusion, v1_evidence_variants
├── docs/                         review_report, primary_cause_rule, v2_matrix, v2_label_audit,
│                                 v2 feasibility notes, evidence-variants note, runs.csv SHA-256
├── logs/                         development/ (steps 2-8), batch_runs/ (taint logs), step9 external-data logs
├── archive/                      superseded runner v1, old live-demo code (as .txt)
├── paper/                        empty placeholder
└── .venv/                        Python 3.12 environment (streamlit, pandas, pyarrow, openpyxl ...)
```

## 9. How to reproduce

```bash
python3 -m unittest discover -s tests -v                       # no cluster needed
python3 src/baseline_detector.py                         # v1 baseline, 150/210
.venv/bin/python src/score_diagnoser.py --diag results/v1_diag.csv --truth data/processed/v1_truth.csv
.venv/bin/python src/score_diagnoser.py --diag results/v2_diag.csv \
    --v2-runs data/v2/v2_runs.csv --v2-truth data/v2/v2_truth.csv
streamlit run dashboard/app.py                                 # dashboard (needs .venv)
# With a cluster (Kind + Volcano + KWOK): run_scenario.py / run_batch.py / run_v2.py / run_default.py
```

## 10. Honest limitations
- Small, synthetic cluster (5 nodes, 3 simulated); `pause` containers; not production-scale or real workloads.
- v1 results are on the development set; only v2 is a true held-out test, and it was scored once.
- Rules depend on this cluster's setup noise and on Volcano's message formats (shown by the 65% default-scheduler result).
- Mixed causes are only partly handled (one cause named, never both); only 3 pairs tested.
- Not covered: affinity, queue capacity, PVC, ResourceQuota, self-clearing problems, whole-cluster CPU admission (CPU kept at 28 or below).
- Recovery is not implemented; `expected_recovery_draft` values are unvalidated ideas.
- v2 healthy-4pod label error is documented but the data still contains it (flagged in `audit_note`).
- No licence on the dataset yet (`dataset/README.md`).
- Working tree has uncommitted work: `dataset/`, `build_dataset.py`, `run_default.py`, `data/live/`, logs, `docs/audits/review_report.md` edit.

## 11. Suggested next steps
1. Add the second diagnosis step (spec vs node labels/taints/capacity) to name both causes in mixed runs.
2. Make the diagnoser scheduler-aware (or add default-scheduler rules) and re-evaluate on a fresh run.
3. Fix the healthy scenario (4 x 1 CPU), and re-run for v3 with more cluster shapes.
4. Implement and measure recovery (suggest vs apply with approval).
5. Write the paper; update `README.md` to include v2, the diagnoser, the dashboard and the dataset package.
