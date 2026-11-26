# Volcano-based Detection, Diagnosis and Recovery of Kubernetes Scheduling Problems

## Run with Make

Run these commands from the project root. Python is selected from `.venv/bin/python`; no activation is required.

```bash
make help      # list commands
make dashboard # open the live-demo dashboard at http://localhost:8599
make test      # unit tests, no cluster
make evaluate  # reproduce saved dataset results, no cluster
make demo      # four live scenarios and diagnosis
make           # tests + all seven v1 scenarios once + validation and scoring
```

For individual steps, run these commands in order (each command finishes before the next):

```bash
make check
make test
make prepare
make run
make validate
make baseline
make diagnose
make score
```

`make prepare` remembers a fresh `outputs/steps.*` folder so later commands use the same data, even in a new terminal. Run it again to start a new experiment. `make run` refuses to append a second experiment to that folder. Processing commands reject incomplete or failed seven-scenario runs. Each step saves its own log. Automatic `make`, `make demo`, and `make evaluate` use separate folders and do not change the selected step-by-step folder.

Live commands require Docker running and the existing `kind-volcano-project` context with Volcano and KWOK ready. They temporarily create workloads; the full run also injects and removes node taints. Run only on the dedicated test cluster, without another manual experiment running. New evidence, scores and a workflow log are saved under a unique `outputs/` subdirectory; existing research datasets are preserved. A failed command stops the workflow. A live-run lock prevents concurrent Make workflows.

`make` runs the implemented prototype, not automatic recovery or the full historical 399-run study. The dashboard is optional. For another interpreter use `make test PYTHON=/path/to/python`.

## 1. What is this project?

Kubernetes decides on which machine (node) every pod will run. This decision is
made by the **scheduler**. Sometimes a pod cannot be placed and stays in the
`Pending` state, and the error message is long and hard to understand.

This project uses **Volcano**, a batch scheduler for Kubernetes that supports
*gang scheduling* (a group of pods must all start together or not at all).
The goal is to:

1. **Detect** that a scheduling problem happened,
2. **Diagnose** the real cause (CPU, memory, label, taint, gang ...),
3. **Recover** by suggesting or applying a fix.

To measure this fairly we first built a **dataset**: we create each problem on
purpose (fault injection), record what the scheduler says, and keep the
true cause as the answer key.

## 2. What was done up to now

| Step | Work done | Where |
|------|-----------|-------|
| 1 | Project set-up and repository | `README.md`, `deploy/` |
| 2 | Created a local Kubernetes cluster with Kind and observed the default scheduler | `deploy/kind-volcano.yaml`, `examples/default-scheduler/` |
| 3 | Installed Volcano and compared gang scheduling with default scheduling | `examples/gang-scheduling/` |
| 4 | Added simulated (fake) nodes with KWOK so we can test large clusters on a laptop | `deploy/kwok-nodes.yaml`, `examples/simulated-nodes/` |
| 5 | Built the scenario runner that measures one experiment | `src/run_scenario.py` |
| 6 | Defined 7 scenarios (1 healthy + 6 faults) and ran a small test batch | `scenarios/` |
| 7 | Ran the full batch: 7 scenarios x 30 repetitions = **210 runs**, with timing fixes | `data/raw/`, `data/processed/runs.csv` |
| 8 | Built a **baseline detector** (reads the message text only) and scored it | `src/baseline_detector.py`, `results/` |
| 9 | Code clean-up: one scenario catalog, no hard-coded paths, systematic folders, unit tests | whole repository, `tests/` |
| 10 | Data validation, stale-event cleaning, and a fresh end-to-end test (14 runs, 0 failures) | `src/preprocess_dataset.py`, `docs/` |

### Baseline result (Step 8)

Accuracy **150 / 210 = 0.714**.

| Cause | Result | Why |
|-------|--------|-----|
| healthy, insufficient_cpu, insufficient_memory, node_selector_mismatch, untolerated_taint | 30 / 30 correct each | The message text names the reason clearly |
| exceeds_cluster_capacity | 0 / 30 | No pod is even created, so there is **no message** to read |
| gang_min_available | 0 / 30 | The available messages do not match a baseline rule, so the prediction is `unknown` |

These two failures are the reason a smarter detector is needed (next phase).
The score reproduces on the historical dataset and also on a fresh test run
(10 / 14 = 0.714).

### Data quality note

The 210 dataset rows (`runs.csv`) are valid: all raw files exist, all rows match
their raw record, and there are no run errors. However, in 150 early raw JSON
files the `events` list also contains scheduling events from *earlier* runs
(8,730 stale events). The summary columns in `runs.csv` are not affected, but
**use `data/processed/run_events.csv` (not the raw `events` lists) whenever
individual events are needed**, for example in the dashboard. That file is
produced by `src/preprocess_dataset.py`, which keeps only events of the
run's own pods (540 clean events). The raw files are never modified. New runs
no longer contain stale events (matched by pod UID).

## 3. The scenarios

The cluster used for all scenarios: 2 real nodes (Kind) and 3 simulated KWOK
nodes (`kwok-node-0..2`, each **4 CPU, 8Gi memory, 110 pods**). Each scenario uses a Volcano Job with a tiny `pause` container. Most target
the KWOK nodes; the selector-mismatch scenario requests an absent label.
The full list with descriptions is in
[`scenarios/v1/scenario_catalog.csv`](scenarios/v1/scenario_catalog.csv).

| # | Scenario | Injected cause (answer key) | What we give to the scheduler | Expected result |
|---|----------|-----------------------------|-------------------------------|-----------------|
| 1 | `healthy-01` | `healthy` | 1 pod asking 1 CPU | Scheduled in about 2 seconds |
| 2 | `cpu-shortage-01` | `insufficient_cpu` | 1 pod asking **16 CPU** (nodes have 4) | Pending: `Insufficient cpu` |
| 3 | `memory-shortage-01` | `insufficient_memory` | 1 pod asking **12Gi** memory (nodes have 8Gi) | Pending: `Insufficient memory` |
| 4 | `cluster-capacity-01` | `exceeds_cluster_capacity` | 1 pod asking **64Gi** memory (more than the whole cluster) | Pending, no pod created, no message |
| 5 | `selector-mismatch-01` | `node_selector_mismatch` | Pod needs node label `disktype=ssd` which no node has | Pending: `didn't match Pod's node affinity/selector` |
| 6 | `taint-01` | `untolerated_taint` | All nodes tainted (`injected/fault=true:NoSchedule`) by a setup script; pod has no toleration | Pending: `untolerated taint` |
| 7 | `gang-unsat-01` | `gang_min_available` | Gang of **8 pods x 3 CPU**, `minAvailable: 8` | Pending: gang not ready, no pod starts |

Scenario 6 has two helper scripts: `taint-01.setup.sh` (adds the taint) and
`taint-01.teardown.sh` (removes it after the run).

## 4. Folder structure

```
volcano-project/
├── README.md                      Project overview (this file)
├── deploy/                        Cluster definitions (infrastructure)
│   ├── kind-volcano.yaml            Kind cluster (control plane + worker)
│   └── kwok-nodes.yaml              3 simulated KWOK nodes
├── scenarios/                     Fault-injection scenarios
│   ├── v1/                          7 development scenarios + scenario_catalog.csv + taint scripts
│   └── v2/                          27 held-out test scenarios + taint setup/teardown scripts
├── src/                           Source code
│   ├── config.py, kube.py           Paths/settings and kubectl wrapper
│   ├── run_scenario.py              Run ONE scenario and record the evidence
│   ├── run_batch.py                 v1: all scenarios for N rounds
│   ├── run_v2.py                    v2: run the test plan
│   ├── run_default.py               Same scenarios on the default Kubernetes scheduler
│   ├── baseline_detector.py         Message-text baseline
│   ├── diagnoser.py                 Frozen rule-based diagnoser
│   ├── score_diagnoser.py           Scoring (only place the answer key is read)
│   └── preprocess_dataset.py, enrich_v1.py, make_v2.py, v2_gate.py,
│       extract_pod_scheduling.py, build_dataset.py, build_workbook.py   Data preparation
├── dashboard/                     Streamlit app (app.py, pages/1_Live_demo.py)
├── tests/                         Unit tests (no cluster needed)
├── examples/                      Early exploration manifests (default-scheduler, gang-scheduling, simulated-nodes)
├── data/                          Evidence and tables
│   ├── raw/                         v1: 210 raw JSON runs
│   ├── processed/                   v1: runs.csv, v1_evidence/truth, run_events, node snapshot
│   ├── v2/                          v2: raw/ (120), default_raw/ (69), runs/truth/plan CSVs
│   ├── live/                        Dashboard demo runs
│   └── external/                    Public Kubernetes defect dataset (git-ignored)
├── dataset/                       Packaged combined dataset (399 runs) + volcano_datasets.xlsx
├── results/                       Diagnoser outputs and score tables
├── docs/                          PROJECT_COMPLETE_GUIDE.md, plus design/, audits/, integrity/
├── logs/                          development/ (steps 2-8), batch_runs/, external_data/
└── archive/                       Superseded code, prototype data, pre-rerun backup (kept, unused)
```

## 5. How to run

**Requirements:** Docker, `kind`, `kubectl`, Volcano installed in the cluster,
the KWOK controller installed and nodes created, and Python 3.9 or newer. The Python code uses only the
standard library (nothing to `pip install`).

```bash
# 1. Create the cluster (once)
kind create cluster --config deploy/kind-volcano.yaml
# Install Volcano and the KWOK controller before applying simulated nodes.
# Their installation manifests are not included in this repository.
kubectl apply -f deploy/kwok-nodes.yaml

# 2. Run one scenario
python3 src/run_scenario.py cpu-shortage-01 --run-id cpu-shortage-01_r1

# 3. Run all 7 scenarios, 30 rounds (210 runs)
python3 src/run_batch.py --rounds 30

# 4. Validate the dataset and build the clean events table
python3 src/preprocess_dataset.py

# 5. Score the baseline detector
python3 src/baseline_detector.py

# 6. Run the unit tests (no cluster needed)
python3 -m unittest discover -s tests -v
```

**Troubleshooting:** if a run stops with `CLEANUP FAILED` and pods stay in
`Terminating` on the `kwok-node-*` nodes, the KWOK controller has lost its pod
watch (this happened after the laptop/cluster was restarted). Restart it with
`kubectl -n kube-system rollout restart deploy/kwok-controller`, then run again.
The runner stops on purpose in this case so that a broken cluster never
produces wrong data.

Useful options: `--wait <seconds>`, `--output-csv <file>`, `--raw-dir <folder>`
(use these to test without touching the real dataset). Run any script with
`--help` to see all options.

## 6. Dataset columns (`data/processed/runs.csv`)

| Column | Meaning |
|--------|---------|
| `run_id` | Unique id: `<scenario>_r<round>_<batch time>` |
| `injected_cause` | True cause we injected (**answer key**, used only for scoring) |
| `scheduled` | Did every pod get a node within the wait time? |
| `wall_clock_to_assignment_s` | Seconds from `kubectl apply` until all pods had a node |
| `api_timestamp_latency_s` | Seconds from pod creation to `PodScheduled` (Kubernetes timestamps) |
| `pod_states`, `podgroup_phase` | State of pods and of the Volcano PodGroup |
| `podgroup_message`, `pod_event_message` | Scheduler messages (input for detection) |
| `run_error`, `cleanup_error` | Empty when everything went fine |

## 7. Next steps

1. Build a smarter detector that also uses structure (is a pod created? how many pods?) and fixes the two 0 % classes.
2. Add a recovery step (suggest or apply the fix).
3. Build the results dashboard from `runs.csv` and `baseline_confusion.csv`.
4. Write the paper in a `paper/` folder.

## 8. Naming and current scope

Python modules, functions, variables, CSV columns, and cause labels use
`snake_case`. Python classes use `PascalCase`, and constants use `UPPER_SNAKE_CASE`.
Kubernetes resources and scenario manifests use lowercase hyphenated names.
Each active scenario name matches its manifest stem and Job `metadata.name`.
Historical experiment filenames are descriptive and need not match resource names.

Run `make dashboard` to launch the review and live-demo dashboard at http://localhost:8599. Select **Live demo**, choose a class and scenario, and click **Run selected scenario**. Docker and the project cluster must be running for live experiments. Each new dashboard demo replaces only the previous results in `outputs/dashboard_demo/`; historical datasets are preserved. **Recorded results** displays saved research results without running experiments. Stop the dashboard with Ctrl+C.
Historical data is retained for reproducibility. The superseded runner is kept in
`archive/superseded_code/` for reference; the maintained implementation is
`src/run_scenario.py`. Redundant files (the 18-run smoke test and one-off
test files in `data/archive/`, and 298 per-run logs that duplicate the raw JSON)
were removed; they remain available in the git history.
New generated run IDs use UTC timestamps including the year and microseconds.
Existing dataset IDs remain unchanged. Run experiments serially against a dedicated
test cluster: the taint scenario modifies nodes, and runners reuse scenario Job names.
Both single and batch commands run the scenario's setup and teardown scripts.

See `docs/audits/review_report.md` for the review findings and validation limits.
