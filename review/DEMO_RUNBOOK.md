# Terminal demonstration for 25 November 2026

Project: `/Users/pavanipasupuleti/volcano-project`

This is a detection-and-diagnosis prototype. Recovery is draft work. The dashboard is optional and is not needed for this demonstration. Keep the original datasets unchanged. The supplied script creates a fresh output directory under `/private/tmp/` each time and prints its location.

## 1. Before the meeting

Start the existing Docker application/runtime, then open Terminal. Do not recreate the cluster: it already exists and its installed Volcano/KWOK controllers were checked on 24 November.

```bash
cd /Users/pavanipasupuleti/volcano-project
source .venv/bin/activate
export PYTHONDONTWRITEBYTECODE=1
python --version
docker info --format '{{.ServerVersion}}'
kind get clusters
kubectl config current-context
kubectl get nodes
kubectl get deployments -n volcano-system
kubectl get deployment kwok-controller -n kube-system
helm list -n volcano-system
```

Expected context: `kind-volcano-project`. If another context is selected, intentionally select the dedicated project cluster before continuing:

```bash
kubectl config use-context kind-volcano-project
```

Expected: five Ready nodes; Volcano deployments 1/1; KWOK deployment 1/1. Confirmed installed images: Volcano v1.15.3, KWOK v0.7.0. Kind real nodes run Kubernetes v1.34.11. Local environment records Python 3.12.10.

Two real-node kindnet Pods were in CrashLoopBackOff during inspection. Nevertheless, all four rehearsed scheduling scenarios succeeded as tests with zero infrastructure/cleanup errors. This does not establish healthy application networking: demonstrate scheduling on simulated nodes, not production application execution. If the API/controller is unavailable tomorrow, use the offline demonstration rather than presenting saved results as live execution.

## 2. Recommended 8–10 minute presentation

1. **Purpose (1 minute):** “I create known scheduling problems, capture Kubernetes evidence, and diagnose the cause with explainable rules. Recovery remains in progress.”
2. **Environment (1 minute):** show `kubectl get nodes`. Explain one Kind control-plane, one Kind worker, and three KWOK simulated nodes declaring 4 CPU / 8 GiB each. Declared capacity is not the same as currently free capacity.
3. **Scenario (1 minute):** open `scenarios/v1/cpu-shortage-01.yaml`. Point to `schedulerName: volcano`, the pause image, node selector and CPU request of 16.
4. **Live execution (about 1–2 minutes):** run the live script below. Explain the four outcomes as printed.
5. **Evidence and diagnosis (2 minutes):** show the output directory's `runs.csv`, `raw/`, and `diagnoses.csv`. Explain that truth is used for scoring after diagnosis, not as an input to the diagnoser.
6. **Evaluation and remaining work (2 minutes):** show the packaged workbook or offline score output. State the mixed-cause limitation and infeasible healthy-case issue explicitly. Explain that recovery is not implemented.

## 3. One-command live demonstration

```bash
bash /Users/pavanipasupuleti/volcano-project/review/demo.sh --live
```

The script checks the context, executes four existing scenarios serially, saves new evidence, runs the improved diagnoser, and prints a comparison. It does not use Streamlit and does not append to the research datasets. The runner removes its own scenario Jobs/Pods after each run. Use this only on the dedicated project cluster and do not run another experiment simultaneously.

| Scenario | Expected evidence | Expected diagnosis |
|---|---|---|
| healthy-01 | Assigned to a node; `scheduled=True` | healthy |
| cpu-shortage-01 | Pending; insufficient CPU message | insufficient_cpu |
| cluster-capacity-01 | Pending PodGroup; no Pods and no message | exceeds_cluster_capacity |
| gang-unsat-01 | Gang cannot satisfy `minAvailable: 8` | gang_min_available |

All four were rehearsed on 24 November with correct diagnoses and no run/cleanup errors. This is a four-case demo, not a new accuracy benchmark. KWOK may mark a simulated Pod Succeeded; that is simulated lifecycle behavior, not proof that a real application executed.

Optional second terminal while the script runs:

```bash
kubectl get pods -w
```

Press Ctrl+C in the watcher to stop watching. After the runner finishes, an empty workload list is expected because it cleans up. Saved JSON is the evidence to show afterward.

## 4. Individual commands if you want to explain each step

```bash
cd /Users/pavanipasupuleti/volcano-project
source .venv/bin/activate
export PYTHONDONTWRITEBYTECODE=1
DEMO_DIR=$(mktemp -d /private/tmp/volcano-manual-demo.XXXXXX)
echo "$DEMO_DIR"

python src/run_scenario.py healthy-01 --wait 20 --output-csv "$DEMO_DIR/runs.csv" --raw-dir "$DEMO_DIR/raw"
python src/run_scenario.py cpu-shortage-01 --wait 20 --output-csv "$DEMO_DIR/runs.csv" --raw-dir "$DEMO_DIR/raw"
python src/run_scenario.py cluster-capacity-01 --wait 20 --output-csv "$DEMO_DIR/runs.csv" --raw-dir "$DEMO_DIR/raw"
python src/run_scenario.py gang-unsat-01 --wait 20 --output-csv "$DEMO_DIR/runs.csv" --raw-dir "$DEMO_DIR/raw"
python src/diagnoser.py --input "$DEMO_DIR/runs.csv" --output "$DEMO_DIR/diagnoses.csv"
cat "$DEMO_DIR/diagnoses.csv"
```

Run commands one at a time. Stop if the runner reports cleanup failure. The `DEMO_DIR` shell variable belongs to that terminal session. No activation is needed when using the supplied `demo.sh`, because it calls the project's Python directly.

Optional full v1 demonstration (all seven cases once):

```bash
python src/run_batch.py --rounds 1 --wait 20 --max-failures 1 --output-csv "$DEMO_DIR/all7.csv" --raw-dir "$DEMO_DIR/all7_raw"
python src/diagnoser.py --input "$DEMO_DIR/all7.csv" --output "$DEMO_DIR/all7_diagnoses.csv"
```

This additional batch includes a taint scenario that temporarily affects all nodes. It is not needed for the short demo, and the full seven-case batch was not rerun in this review.

## 5. Offline demonstration / fallback

```bash
bash /Users/pavanipasupuleti/volcano-project/review/demo.sh --offline
```

This runs 11 unit tests, validates raw v1 evidence, regenerates clean event output in a temporary directory, reproduces baseline scoring, and recomputes diagnoses/scores for v1, v2 and the default scheduler. No cluster connection is needed. Call it “reproducing results from recorded experiments.” This complete script was executed successfully during the review.

Expected results:

- v1 baseline: 150/210 = 71.4%.
- v1 diagnoser: 210/210; this is the development set, not an independent test.
- v2: 115/120 any-cause correct; 100/120 all-causes correct (scorer rounds to 96% / 83%).
- All 15 mixed-cause v2 runs fail to name both causes.
- Five nominally healthy v2 runs are infeasible; preserve the original scores and explain the audit separately.
- Default scheduler: 45/69 any-cause correct (65% rounded). The rules do not transfer perfectly.

To show the prepared dataset without a dashboard:

```bash
open /Users/pavanipasupuleti/volcano-project/dataset/volcano_datasets.xlsx
```

## 6. What to show in the file browser

Start with `deploy/`, `scenarios/v1/`, `src/run_scenario.py`, `src/diagnoser.py`, `results/` and `dataset/volcano_datasets.xlsx`. Show `tests/` if asked about verification. Use `scenarios/v2/` and `data/v2/` to explain held-out evaluation.

Do not spend the demo browsing `.venv`, `.git`, caches, historical logs, the archive or the downloaded external reference package. They need not be deleted to keep the presentation focused.

## 7. Troubleshooting and limits

- Docker/API unavailable: start the existing runtime and repeat preflight; use offline mode if unavailable.
- Wrong context: select only `kind-volcano-project` for this demo.
- KWOK cleanup failure: stop further runs. Inspect `kubectl get pods` and `kubectl logs -n kube-system deployment/kwok-controller --tail=50`. Restarting the controller is a separate repair action; do not repeatedly run experiments into a failed cleanup.
- Do not run `make_v2.py` or `enrich_v1.py` just to start the project. They are one-time generators and intentionally refuse to overwrite existing output.
- Do not use default output arguments for a fresh presentation run: they point to existing research datasets.
- Existing-cluster demo readiness has been checked. A clean installation on another machine is not packaged fully: dependency declarations and complete pinned controller installation steps remain to be prepared.
- The terminal prototype is not a recovery engine, a continuously running cluster monitor, or a production-ready application.
