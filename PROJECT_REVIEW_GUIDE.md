> Historical document. Dashboard and recovery instructions below describe an earlier version. Use the repository README and `docs/design/project-layout.md` for the current single Streamlit application.

# PROJECT_REVIEW_GUIDE

**A Volcano-Based Framework for Detection and Recovery of Kubernetes Scheduling Problems** (M.Tech)

Written from reading the code and running the safe commands on 25 Nov 2026. Where something is not implemented, this guide says so.

---

## 0. Quick answer: "If I remove the hardcoded values, does it affect the project?"

**Yes, it does, and it depends on the value.** The hardcoded values fall into three groups:

| Group | Examples | If removed or changed |
|---|---|---|
| **A. Required for the code to run** | `SCHEDULER_NAME="volcano"` (`src/config.py:23`), the paths in `config.py:12-21`, the column list `EVIDENCE_COLS` (`src/diagnoser.py:20`), the message strings in `MESSAGE_RULES` (`src/baseline_detector.py:23`), `schedulerName: volcano` in every scenario YAML | The code **crashes** (`NameError`, file not found) or **silently diagnoses wrongly**. Removing a message string means that cause becomes `unknown`. |
| **B. Tuning values** | `DEFAULT_WAIT_SECONDS=20` (`config.py:24`), `KUBECTL_TIMEOUT_SECONDS=30`, `CLEANUP_TIMEOUT_SECONDS=45`, `POLL_INTERVAL_SECONDS=1` (`config.py:25-27`), `--wait 45` (`run_v2.py:49`), `--wait 40` (`run_default.py:76`) | The code still runs, but **results change**. A shorter wait can record a pod as "not scheduled" before the scheduler has finished, so a healthy run gets scored wrongly. A shorter timeout makes cleanup fail. |
| **C. Safety guards** | context `kind-volcano-project`, namespaces `volcano-system` and `kube-system`, `--max-failures 1` (`scripts/project.sh`) | The code runs, but it **loses protection**. The context check stops you from running experiments on the wrong cluster. |

**Rule of thumb:** do not delete them. If you want to remove them later, first move each one into a config file or an environment variable with the **same default**, then re-run `make test` and `make evaluate` and confirm the numbers are identical. A hardcoded value that is replaced without a default makes the project fail.

The `config.py` header says nothing is hardcoded elsewhere, but this is only partly true. Other files do hardcode values (see section 16).

---

## 1. Project overview

The project builds a testbed on Kubernetes with the **Volcano** batch scheduler. It deliberately injects scheduling faults (not enough CPU, not enough memory, wrong node selector, taint, gang constraint, cluster too small). It records what Kubernetes and Volcano report, then checks whether two detectors can name the cause.

- **Baseline detector** reads the scheduler message text only and uses simple string matching.
- **Diagnoser** is an improved rule-based classifier. It uses counts and context to separate real causes from setup noise.
- Both are scored against the known injected cause.

## 2. Problem statement

When a pod or batch job stays `Pending`, Kubernetes gives only a long event string. Volcano adds PodGroup messages for gang scheduling. Operators have to read these messages by hand and work out which constraint (CPU, memory, taint, selector or gang) is blocking the workload. The project asks how reliably this can be automated.

## 3. Objectives (and status)

| Objective | Status |
|---|---|
| Reproducible cluster with Volcano and simulated nodes | Implemented (`deploy/`) |
| Fault-injection scenarios (v1: 7, v2: about 30 variants) | Implemented (`scenarios/`) |
| Capture scheduling evidence (events, PodGroup) | Implemented (`src/run_*.py`) |
| Detect failure and classify the cause | Implemented (`baseline_detector.py`, `diagnoser.py`) |
| Measure accuracy (confusion matrix, precision, recall) | Implemented (`score_diagnoser.py`) |
| Compare default scheduler against Volcano | Implemented (`run_default.py`, results in `results/default_diag.csv`) |
| **Automatic recovery, retry and rescheduling** | **NOT implemented.** Only draft suggestions exist as a dataset column (`RECOVERY` dict, `src/enrich_v1.py:26-34`), labelled "not validated". |
| **Continuous live monitoring** | **NOT implemented.** Evidence is captured once per run after a fixed wait. |

## 4. Architecture (what the code really does)

```mermaid
flowchart LR
  A[Scenario YAML<br/>scenarios/] --> B[run_scenario / run_v2 / run_default<br/>kubectl apply]
  B --> C[Kubernetes + Volcano scheduler<br/>kind cluster + KWOK nodes]
  C --> D[Outcome capture after fixed wait<br/>pod events, PodGroup phase/message]
  D --> E[(runs.csv + raw JSON)]
  E --> F[Baseline detector<br/>string rules]
  E --> G[Diagnoser<br/>rules + noise filtering]
  F --> H[score: confusion matrix]
  G --> H
  G -.-> R[Recovery decision + retry<br/>PLANNED, not implemented]
  R -.-> H
  style R stroke-dasharray: 5 5
```

Solid lines are implemented. Dashed lines are planned.

**Parts of the architecture:**
- **Cluster:** `kind` (Kubernetes in Docker) with 1 control-plane and 1 real worker (`deploy/kind-volcano.yaml`), plus fake **KWOK** nodes (`deploy/kwok-nodes.yaml`) so large node capacities can be simulated without real machines.
- **Workloads:** Volcano `Job` objects (`batch.volcano.sh/v1alpha1`, `schedulerName: volcano`) and plain Pods for the default-scheduler comparison.
- **Volcano:** replaces the default scheduler for these jobs. It provides **PodGroup** and **gang scheduling**: a job with `minAvailable: N` starts only if all N pods can be placed.

## 5. Folder structure

| Folder / file | Purpose | Needed to run? |
|---|---|---|
| `Makefile`, `scripts/` | Entry points (`project.sh`, `steps.sh`) | Yes |
| `src/` | All Python code | Yes |
| `scenarios/v1`, `scenarios/v2` | Fault-injection manifests, setup/teardown scripts, catalogs | Yes (live runs) |
| `deploy/` | kind cluster and KWOK node definitions | Only to build the cluster |
| `examples/` | Early learning manifests (default scheduler, gang, KWOK) | No |
| `data/processed`, `data/v2` | Recorded results, evidence CSVs and raw JSON | Yes for `make evaluate` |
| `data/raw`, `data/live`, `data/external` | Raw captures and live demo output | Evidence only |
| `dataset/` | Cleaned, documented dataset plus Excel export | No (export) |
| `results/` | Saved confusion matrices and diagnosis CSVs | No (outputs) |
| `outputs/` | A new folder is created by every make run | No (generated) |
| `tests/` | `test_framework.py`, 11 unit tests | For `make test` |
| `dashboard/` | The original Streamlit dashboard (reads data and can call kubectl) | No |
| `dashboard_prototype/` | **New** review dashboard (real recorded data) | No (`make dashboard`) |
| `docs/` | `design/` (rules), `audits/` (reviews), `integrity/` (hashes) | No |
| `review/` | Previous review notes, demo runbook, file inventory | No |
| `logs/development/` | Step-by-step logs from building the project | No |
| `archive/` | Old versions and prototype data | No |
| `paper/` | Empty | No |

## 6. Important files

### Category A: Must explain

| File | What it does | Key functions | Input → Output |
|---|---|---|---|
| `src/run_scenario.py` | Runs one v1 scenario against the cluster: runs the setup script, applies the YAML, polls until the wait time ends, captures events and the PodGroup, cleans up | main flow plus `kubectl` helpers | scenario name → row in `runs.csv` plus raw JSON |
| `src/run_batch.py` | Runs all catalog scenarios for N rounds and stops after too many failures | `main` | `--rounds`, `--wait`, `--max-failures` → many rows |
| `src/baseline_detector.py` | **Baseline detector.** Takes the message text after "Origin reason is" and returns the first cause whose string appears | `predict`, `score`, `per_class_metrics` | `runs.csv` → confusion CSV |
| `src/diagnoser.py` | **Diagnosis.** Parses "0/N nodes are unavailable: …", counts causes, drops setup noise, detects gang `minAvailable` | `parse_event`, `min_available`, `diagnose` | evidence columns only → primary cause plus cause list |
| `src/score_diagnoser.py` | Compares diagnoses with the injected truth | main | diag CSV + truth → accuracy tables |
| `src/config.py` | Shared paths, timeouts and the scenario catalog loader | `load_catalog` | none → constants |

### Category B: Supporting
`src/kube.py` (kubectl wrapper), `src/run_v2.py` and `src/v2_gate.py` (v2 experiment and quality gate), `src/run_default.py` (default scheduler runs), `src/preprocess_dataset.py` (cleans events), `scripts/project.sh` and `steps.sh`, `deploy/*.yaml`, `scenarios/**`, `tests/test_framework.py`.

### Category C: Optional or experimental
`src/build_dataset.py`, `build_workbook.py`, `enrich_v1.py`, `make_v2.py`, `extract_pod_scheduling.py` (one-off dataset builders), `archive/`, `logs/development/`, `docs/audits/`, `review/`, `dashboard/` (the original one).

## 7. How the core code works

### Baseline detector (`src/baseline_detector.py`)
1. If `scheduled == "True"` → `healthy`.
2. Otherwise take the pod event message (or the PodGroup message if there is none).
3. Cut the text after `"Origin reason is"` (`REASON_MARKER`).
4. Check four strings in order (`MESSAGE_RULES`, line 23): "Insufficient cpu", "Insufficient memory", "untolerated taint", "didn't match Pod's node affinity/selector".
5. No match → `unknown`.

**Weakness:** it cannot see gang failures or cluster-capacity problems, and it is fooled when a message mentions several causes (for example the simulated setup noise). On the saved v1 data it gets **150/210 = 71.4%**.

### Diagnoser (`src/diagnoser.py`)
1. Uses **only** the evidence columns (`EVIDENCE_COLS`, line 20). It never sees the answer key.
2. If `run_error` is set → `error`. If scheduled → `healthy`.
3. No message and a Pending PodGroup with no pods → `exceeds_cluster_capacity`.
4. `parse_event` counts how many of the N nodes report each cause.
5. **Noise filter:** a selector mismatch counts only if it covers **all** nodes (`k < n`, line 70). A taint counts only if more than one node reports it (`k <= 1`, line 72).
6. If the PodGroup message has `minAvailable > 1` → `gang_min_available` (line 78).
7. The remaining causes are sorted by count, then by `PRIORITY`.

### Failure detection
Detection here means `scheduled != True` after the wait. It is a post-hoc check on a fixed time window, not an event stream.

### Recovery
**Not implemented.** The code stores a draft recommendation per cause (for example `add_capacity_or_resize_with_approval`, `flag_unrecoverable`) as dataset metadata only. No code retries, resizes, reschedules or patches anything. Say this plainly at the review, and present recovery as the next stage built on the diagnoser.

### Volcano integration
Scenario YAMLs set `schedulerName: volcano` and use Volcano `Job` and `PodGroup`. Gang failures appear in the PodGroup message. The `Makefile` check waits for the `volcano-admission`, `volcano-controllers` and `volcano-scheduler` deployments in `volcano-system`.

## 8. Measured results (from `make evaluate`, run 25 Nov 2026)

| Dataset | Runs | Diagnoser any-correct | all-correct |
|---|---:|---:|---:|
| v1 (the data the rules were written from) | 210 | 100% | 100% |
| v2 (held-out, includes mixed causes) | 120 | 96% | 83% |
| Default scheduler (not Volcano) | 69 | 65% | 57% |

Baseline on v1: 71.4% accuracy.

Be honest about these. The v1 score is **in-sample**, so use the v2 number as the fair one. The default-scheduler score is lower because the rules were designed for Volcano messages, and the saved results show `node_selector_mismatch` and `mixed_cause` never get recognised there. `exceeds_cluster_capacity` is diagnosed as `insufficient_memory` on default-scheduler runs.

## 9. Makefile commands

| Command | What it runs | Needs cluster? |
|---|---|---|
| `make` / `make all` | `project.sh all`: checks, unit tests, 1 round of 7 scenarios, validate, baseline, diagnose, score | **Yes** |
| `make demo` | 4 live scenarios (healthy-01, cpu-shortage-01, cluster-capacity-01, gang-unsat-01), then scoring | **Yes** |
| `make check` | Verifies Docker, context `kind-volcano-project`, nodes Ready, Volcano and KWOK deployments | Yes (read-only) |
| `make test` | `python -m unittest discover -s tests` | No |
| `make evaluate` | Recomputes scores from saved datasets into a new `outputs/evaluate.*` folder | No |
| `make prepare/run/validate/baseline/diagnose/score` | The same pipeline as separate steps (`steps.sh`) | `run` only |
| `make help` | Prints usage | No |
| **`make dashboard`** (new) | Starts the prototype dashboard on port 8599 | No |

**Checked:** every file the targets call exists, and `make -n` parses all of them. `make test` and `make evaluate` ran successfully.

**Inconsistencies to know about:**
- `docs/PROJECT_COMPLETE_GUIDE.md` still uses the old names `cluster/` and `experiments/`. The current names are `deploy/` and `examples/`. The README had no old names in my search.
- Scripts and Makefile use `unittest`, so `pytest` is not needed (and not installed).
- `make all` sets `--max-failures 1`, but the `run_batch.py` default is 5 (`run_batch.py:66`).
- Locks (`outputs/.live-lock`, `.steps-lock`) are left behind if a run is killed.
- Each make run creates a new `outputs/` folder, so the folder grows.
- `src/__pycache__` exists even though `PYTHONDONTWRITEBYTECODE` is set (it predates that setting).

## 10. Audit and report folders

| Folder | Why it exists | Made by | Required to run? | Safe to leave? |
|---|---|---|---|---|
| `docs/audits/` (`review_report.md`, `v2_label_audit.md`) | Written reviews of results and labels (for example a healthy scenario that was actually infeasible) | Manually | No | Yes |
| `docs/design/` | Rules and plans: the primary-cause rule, v2 matrix, feasibility checks | Manually | No (explains the design) | Yes |
| `docs/integrity/` | SHA-256 hashes and raw variants proving the v1 data was not altered | Script plus manual | No | Yes. Keep it as evidence. |
| `review/` | Pre-presentation inventory (655 files), cleanup suggestions, demo runbook, `demo.sh` | Manually | No | Yes |
| `results/` | Saved confusion matrices and diagnosis CSVs | Generated by scripts | No (outputs, but `baseline_confusion.csv` is a default output path) | Yes |
| `outputs/` | One folder per make run (logs, CSVs, scores) | Generated automatically | No | Yes. Old runs may be deleted only by you. |
| `logs/development/` | Step-by-step history of building the cluster and experiments | Captured output | No | Yes |
| `archive/` | Old code, prototype data and backups | Moved manually | No | Yes |
| `dataset/` | Cleaned, documented data and an Excel export | Generated by `build_*` scripts | No | Yes |

## 11. Hardcoded values report

For all rows: the value exists so the experiment is reproducible. Nothing here was changed or removed.

| File:line | Value | Why | If removed or changed | Runs depend on it? | Recommendation |
|---|---|---|---|---|---|
| `src/config.py:23` | `SCHEDULER_NAME="volcano"` | Names the scheduler under test | The name is used in the code; changing it labels or runs the wrong scheduler | Yes | Keep as the default; allow an env override |
| `config.py:24` | `DEFAULT_WAIT_SECONDS=20` | How long to wait for scheduling | Too short → healthy pods scored as failed; too long → slow runs | Yes (default) | Config file or CLI flag (a flag already exists) |
| `config.py:25` | `KUBECTL_TIMEOUT_SECONDS=30` | Max time for one kubectl call | Lower values can cause false timeouts | Yes | Env var |
| `config.py:26` | `CLEANUP_TIMEOUT_SECONDS=45` | Max time for resource deletion | Too short → `cleanup_error`, and the run is rejected by the scorer | Yes | Env var |
| `config.py:27` | `POLL_INTERVAL_SECONDS=1` | Polling rate | Timing precision (about ±1 s) changes | No (tuning) | Keep |
| `config.py:12-21` | Paths `scenarios/v1`, `data/raw`, `data/processed/runs.csv`, `results/`, `logs/batch_runs` | Project layout | A wrong path → file-not-found | Yes | Keep (they are relative to `PROJECT_ROOT`) |
| `src/baseline_detector.py:23-28` | Four message strings | Kubernetes/Volcano wording | A removed string → that cause becomes `unknown` | Yes (it is the detector) | Keep in code; this is the model |
| `baseline_detector.py:30` | `"Origin reason is"` | Marker in Volcano messages | Without it the whole message is searched and noise wins | Yes | Keep |
| `src/diagnoser.py:20` | `EVIDENCE_COLS` | The allow-list that stops the answer key leaking into the diagnoser | Removing it can leak labels and invalidate scoring | Yes | Keep |
| `diagnoser.py:22` | `PRIORITY` order | Breaks ties between causes | Changes results on ties | Yes | Keep |
| `diagnoser.py:70, 72, 78` | `k < n`, `k <= 1`, `ma > 1` | Setup-noise rules for the 2 real Kind nodes and the control-plane taint | Real faults vanish, or noise gets reported as a cause | Yes | Keep. These are the diagnosis rules, so document them. If the cluster shape changes, make them configurable. |
| `src/run_v2.py:49` | `--wait` default 45 | v2 needs longer observation | Shorter → false failures | Default only | CLI flag exists |
| `src/run_default.py:76`, `:73` | `--wait 40`, `--per-scenario 3` | Same idea, plus the repeats per scenario | Changes sample size | Default only | CLI flag exists |
| `run_default.py:29, :129` | timeout 60 and 90 s | kubectl and delete timeouts | Cleanup failures | Yes | Move to `config.py` (a duplicate of the config values) |
| `run_default.py:67` | `sleep(2)` | Poll interval | Timing | No | Keep |
| `src/run_batch.py:64, 66` | `--rounds 3`, `--max-failures 5` | Batch defaults | Changes how long the batch runs | Default only | Keep |
| `scripts/project.sh:20-21` | Context `kind-volcano-project` | Prevents running on the wrong cluster | Could run experiments on a real cluster | Safety | Keep (move to an env var only if you keep this check) |
| `project.sh:34, 36` | `volcano-system`, `kube-system`, 3 deployment names | Where Volcano and KWOK are installed | `make check` fails | Yes | Keep or use env vars |
| `project.sh:58, 61`, `steps.sh:41` | `--wait 20 --max-failures 1`, demo scenario list | Short demo settings | The demo gets slower or longer | Default only | Keep |
| `deploy/kind-volcano.yaml:3,6` | Cluster name `volcano-project`, node image `v1.34.11` | Must match context `kind-volcano-project` | A name change breaks the context check | Yes | Keep |
| `scenarios/**/*.yaml` | `schedulerName: volcano`, CPU/memory values (for example cpu `"16"` in `cpu-shortage-01`), node selectors, taints | **These are the experiments.** The values are chosen to fit or exceed the node capacity | Changing them changes what the scenario tests, and the ground-truth label may become wrong | Yes | Never change without updating the catalog (see `docs/audits/v2_label_audit.md` for such a case) |
| `dashboard/app.py:89` | `kubectl get nodes`, timeout 20 | Optional live panel | The dashboard panel only | No | Keep |
| `dashboard_prototype/app.py` | Port 8599 (in the Makefile); reads `data/` paths and imports `src/diagnoser.py` and `baseline_detector.py` | Display only | If those files move, the dashboard shows an error. Nothing else depends on it | No | Edit freely |

Line numbers come from the working tree on 25 Nov 2026. Re-check them if the files are edited. Values inside the v2 scenario YAMLs and shell setup scripts follow the same rule as the last-but-two row.

## 12. Bugs, risks and incomplete parts

1. **Recovery and retry do not exist.** This is the biggest gap against the project title.
2. **The v1 result of 100% is in-sample.** The rules were derived from it. Present v2 (96% / 83%) as the honest number.
3. **Poor default-scheduler generalisation** (65%). The diagnoser is tied to Volcano message wording.
4. **The diagnoser noise rules are specific to this cluster** (2 real nodes plus KWOK nodes). A different topology would break them.
5. **Fixed wait window** can misclassify slow but healthy schedules.
6. **Uncommitted reorganisation.** Git shows many renames; check that docs and guides use the new paths.
7. **`Makefile` and `scripts/` are untracked in git** (`git status` shows them as `??`). Commit them or they will be missing from a fresh clone.
8. **Duplicate timeout constants** in `run_default.py` instead of `config.py`.
9. **`docs/PROJECT_COMPLETE_GUIDE.md` (lines ~224-226) still shows the old folder names** `cluster/` and `experiments/`; the real folders are `deploy/` and `examples/`.
10. **`paper/` is empty; `src/__pycache__` is stray.**
11. **Original `dashboard/pages/1_Live_demo.py` can run live experiments** through a subprocess. Do not click it during the review unless the cluster is ready.

## 13. Implemented vs partial vs planned

| Implemented | Partial | Planned |
|---|---|---|
| Cluster definition, scenarios, runners, evidence capture, baseline detector, diagnoser, scoring, unit tests, default-scheduler comparison | Recovery (draft labels only), dashboards (the original reads recorded results; the new one replays recorded data and runs the real detectors) | Live monitoring, automatic recovery, retry/rescheduling, recovery success measurement |

## 14. Execution steps

No cluster needed:
```bash
make test        # 11 unit tests
make evaluate    # recompute all scores from saved data → outputs/evaluate.<id>/
make dashboard   # review dashboard on recorded data
```
With the cluster (Docker running, context `kind-volcano-project`):
```bash
make check
make demo        # 4 live scenarios; or make all for all 7
```

**Order of execution inside a live run:** `project.sh` checks Docker and context → verifies nodes and Volcano deployments → creates `outputs/<mode>.<id>/` → `run_scenario.py` (setup script → `kubectl apply` → poll for the wait window → record events and PodGroup → delete resources → teardown) → `preprocess_dataset.py` (validate and clean) → `baseline_detector.py` → `diagnoser.py` → `score_diagnoser.py`.

## 15. Dashboard launch instructions

```bash
cd /Users/pavanipasupuleti/volcano-project
make dashboard
```
Streamlit starts a local server and opens the browser at `http://localhost:8599`. If the browser does not open, open that address by hand. **Stop it with `Ctrl+C` in the terminal.**

The dashboard (`dashboard_prototype/app.py`) is read-only and shows **real recorded data**, not mock numbers. It loads the saved experiment files in `data/` and runs the project's own `baseline_detector.py` and `diagnoser.py` on them when the page loads. Use the sidebar to switch between **v1 (7 classes)**, **v2 (8 classes, 27 scenarios)** and the **default-scheduler comparison**. Pages: Results (per-class and per-scenario accuracy), Failure classification (confusion matrices), Run explorer (raw evidence → diagnosis), Try the diagnoser (type a message), Architecture & status.

It contacts no cluster, writes no files, and shows no recovery numbers, because recovery is not implemented. The existing `dashboard/` app is separate and untouched. It still says the diagnoser is "Not built yet", which is out of date.

## 16. Concepts you should know

- **Pod, Node, scheduler:** the scheduler binds a Pending pod to a node that fits.
- **Requests vs allocatable:** a pod fits only if its CPU and memory requests are no more than a node's free allocatable resources.
- **Taints and tolerations:** a taint repels pods unless they carry a matching toleration.
- **nodeSelector / affinity:** the pod only runs on nodes with matching labels.
- **Volcano:** a batch scheduler for Kubernetes. **PodGroup:** a group of pods scheduled together. **Gang scheduling and `minAvailable`:** all or nothing.
- **kind / KWOK:** a local cluster in Docker, and fake nodes that make the cluster look larger.
- **Fault injection and ground truth:** the cause is injected on purpose, so it is known for scoring.
- **Confusion matrix, precision, recall, F1.** **In-sample vs held-out evaluation.**

## 17. Questions faculty may ask

1. **Where is recovery?** It is not implemented. The diagnosis is the prerequisite. Draft recovery actions per cause are recorded, and automated retry and rescheduling is future work.
2. **Why is the baseline weak?** It matches one string, so it misses gang and capacity failures and cannot tell setup noise from a real cause.
3. **Is 100% on v1 meaningful?** No, it is in-sample. The v2 held-out result is 96% any-correct and 83% all-correct.
4. **Why did the default scheduler score lower?** The messages differ, there is no PodGroup, and the rules were written for Volcano.
5. **Why KWOK?** It simulates many large nodes without real hardware.
6. **Why does the diagnoser ignore some selector or taint messages?** The two real Kind nodes and the control-plane taint always produce noise.
7. **How do you avoid label leakage?** `EVIDENCE_COLS` is an allow-list, and `injected_cause` is used only in scoring.
8. **What happens if the wait is too short?** Slow schedules are misread as failures.
9. **Is the dashboard live data?** It is a replay of recorded experiment data, with the real detectors run on it at load time. It does not watch a running cluster.
10. **What would you do next?** Event-driven monitoring (a Kubernetes watch), policy-based recovery with approval, measurement of recovery time and success rate.
11. **Which hardcoded values matter most?** See section 0 and section 11.
