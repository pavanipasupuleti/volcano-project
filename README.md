# Volcano-based Detection, Diagnosis and Recovery of Kubernetes Scheduling Problems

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
| 1 | Project set-up and repository | `README.md`, `cluster/` |
| 2 | Created a local Kubernetes cluster with Kind and observed the default scheduler | `cluster/kind-volcano.yaml`, `experiments/01_default_scheduler/` |
| 3 | Installed Volcano and compared gang scheduling with default scheduling | `experiments/02_gang_scheduling/` |
| 4 | Added simulated (fake) nodes with KWOK so we can test large clusters on a laptop | `cluster/kwok-nodes.yaml`, `experiments/03_simulated_nodes/` |
| 5 | Built the scenario runner that measures one experiment | `framework/run_scenario.py` |
| 6 | Defined 7 scenarios (1 healthy + 6 faults) and ran a small test batch | `scenarios/` |
| 7 | Ran the full batch: 7 scenarios x 30 repetitions = **210 runs**, with timing fixes | `data/raw/`, `data/processed/runs.csv` |
| 8 | Built a **baseline detector** (reads the message text only) and scored it | `framework/baseline_detector.py`, `results/` |
| 9 | Code clean-up: one scenario catalog, no hard-coded paths, systematic folders, unit tests | whole repository, `tests/` |
| 10 | Data validation, stale-event cleaning, and a fresh end-to-end test (14 runs, 0 failures) | `framework/preprocess_dataset.py`, `docs/` |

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
produced by `framework/preprocess_dataset.py`, which keeps only events of the
run's own pods (540 clean events). The raw files are never modified. New runs
no longer contain stale events (matched by pod UID).

## 3. The scenarios

The cluster used for all scenarios: 2 real nodes (Kind) and 3 simulated KWOK
nodes (`kwok-node-0..2`, each **4 CPU, 8Gi memory, 110 pods**). Each scenario uses a Volcano Job with a tiny `pause` container. Most target
the KWOK nodes; the selector-mismatch scenario requests an absent label.
The full list with descriptions is in
[`scenarios/scenario_catalog.csv`](scenarios/scenario_catalog.csv).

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
├── README.md                    This file
├── cluster/                     Cluster definitions
│   ├── kind-volcano.yaml          Kind cluster (control plane + 1 worker)
│   └── kwok-nodes.yaml            3 simulated KWOK nodes
├── scenarios/                   Fault-injection scenarios
│   ├── scenario_catalog.csv       Single list of all scenarios and their true cause
│   ├── <scenario>.yaml            One Volcano Job per scenario
│   └── taint-01.setup.sh / .teardown.sh
├── framework/                   Source code
│   ├── config.py                  Paths, settings, catalog loader (no hard-coding elsewhere)
│   ├── kube.py                    kubectl wrapper
│   ├── run_scenario.py            Run ONE scenario and record the result
│   ├── run_batch.py               Run ALL scenarios for N rounds
│   ├── preprocess_dataset.py      Validate dataset, build clean events table
│   └── baseline_detector.py       Message-text baseline and its scoring
├── tests/test_framework.py      11 unit tests (no cluster needed)
├── archive/superseded_code/     Old runner version (kept for reference only)
├── data/
│   ├── raw/                       One JSON file per run (full evidence), 210 files
│   ├── processed/runs.csv         Dataset: one row per run (210 rows)
│   ├── processed/run_events.csv   Clean scheduling events (built by preprocess_dataset.py)
│   ├── processed/node_capacity_snapshot.json   Node capacity at dataset time
│   └── archive/prototype/         Evidence of early checks: 12Gi memory check,
│                                  timer tests, and the excluded rows
├── results/baseline_confusion.csv   Baseline confusion matrix
├── experiments/                 Early exploration steps
│   ├── 01_default_scheduler/
│   ├── 02_gang_scheduling/
│   └── 03_simulated_nodes/
├── logs/
│   ├── development/               Logs of set-up steps 2-8
│   └── batch_runs/                Created automatically when a batch runs
└── docs/                        Naming conventions and review results
```

## 5. How to run

**Requirements:** Docker, `kind`, `kubectl`, Volcano installed in the cluster,
the KWOK controller installed and nodes created, and Python 3.9 or newer. The Python code uses only the
standard library (nothing to `pip install`).

```bash
# 1. Create the cluster (once)
kind create cluster --config cluster/kind-volcano.yaml
# Install Volcano and the KWOK controller before applying simulated nodes.
# Their installation manifests are not included in this repository.
kubectl apply -f cluster/kwok-nodes.yaml

# 2. Run one scenario
python3 framework/run_scenario.py cpu-shortage-01 --run-id cpu-shortage-01_r1

# 3. Run all 7 scenarios, 30 rounds (210 runs)
python3 framework/run_batch.py --rounds 30

# 4. Validate the dataset and build the clean events table
python3 framework/preprocess_dataset.py

# 5. Score the baseline detector
python3 framework/baseline_detector.py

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

The dashboard is deferred; no dashboard implementation or dependencies are present.
Historical data is retained for reproducibility. The superseded runner is kept in
`archive/superseded_code/` for reference; the maintained implementation is
`framework/run_scenario.py`. Redundant files (the 18-run smoke test and one-off
test files in `data/archive/`, and 298 per-run logs that duplicate the raw JSON)
were removed; they remain available in the git history.
New generated run IDs use UTC timestamps including the year and microseconds.
Existing dataset IDs remain unchanged. Run experiments serially against a dedicated
test cluster: the taint scenario modifies nodes, and runners reuse scenario Job names.
Both single and batch commands run the scenario's setup and teardown scripts.

See `docs/review_report.md` for the review findings and validation limits.
