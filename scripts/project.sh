#!/usr/bin/env bash
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-.venv/bin/python}"
export PYTHONDONTWRITEBYTECODE=1
MODE="${1:-all}"
case "$MODE" in all|demo|test|evaluate|check) ;; *) echo 'Unknown mode; use make help.' >&2; exit 2 ;; esac
if ! "$PYTHON" -c 'import sys; assert sys.version_info >= (3, 9)' ; then
  echo 'Python 3.9+ is required. Use the existing .venv or set PYTHON=/path/to/python.' >&2
  exit 1
fi
if [[ "$MODE" == test ]]; then
  exec "$PYTHON" -m unittest discover -s tests -v
fi
mkdir -p outputs
if [[ "$MODE" == all || "$MODE" == demo || "$MODE" == check ]]; then
  for tool in docker kubectl; do
    command -v "$tool" >/dev/null || { echo "Required command missing: $tool" >&2; exit 1; }
  done
  if [[ "$(kubectl config current-context)" != kind-volcano-project ]]; then
    echo 'Select the dedicated project cluster: kubectl config use-context kind-volcano-project' >&2
    exit 1
  fi
  # One live workflow at a time, including separate make processes.
  if ! mkdir outputs/.live-lock 2>/dev/null; then
    echo 'Another live workflow may be running. If it was killed, confirm no experiment is active before removing outputs/.live-lock.' >&2
    exit 1
  fi
  trap 'rmdir outputs/.live-lock' EXIT
  docker info --format '{{.ServerVersion}}'
  kubectl get nodes --request-timeout=10s
  kubectl wait --for=condition=Ready nodes --all --timeout=20s --request-timeout=10s
  for component in volcano-admission volcano-controllers volcano-scheduler; do
    kubectl rollout status "deployment/$component" -n volcano-system --timeout=20s --request-timeout=10s
  done
  kubectl rollout status deployment/kwok-controller -n kube-system --timeout=20s --request-timeout=10s
fi
if [[ "$MODE" == check ]]; then
  echo "Cluster prerequisites passed."
  exit 0
fi
OUT=$(mktemp -d "$PWD/outputs/$MODE.XXXXXX")
printf '\nResults directory: %s\n' "$OUT"
# Keep a transcript, including failures, inside each new output directory.
exec > >(tee "$OUT/workflow.log") 2>&1
if [[ "$MODE" == evaluate ]]; then
  "$PYTHON" src/preprocess_dataset.py --output "$OUT/clean_events.csv"
  "$PYTHON" src/baseline_detector.py --output "$OUT/baseline_confusion.csv"
  "$PYTHON" src/diagnoser.py --input data/processed/v1_evidence.csv --output "$OUT/v1_diag.csv"
  "$PYTHON" src/score_diagnoser.py --diag "$OUT/v1_diag.csv" --truth data/processed/v1_truth.csv | tee "$OUT/v1_scores.txt"
  "$PYTHON" src/diagnoser.py --input data/v2/v2_runs.csv --output "$OUT/v2_diag.csv"
  "$PYTHON" src/score_diagnoser.py --diag "$OUT/v2_diag.csv" --v2-runs data/v2/v2_runs.csv --v2-truth data/v2/v2_truth.csv | tee "$OUT/v2_scores.txt"
  "$PYTHON" src/diagnoser.py --input data/v2/default_runs.csv --output "$OUT/default_diag.csv"
  "$PYTHON" src/score_diagnoser.py --diag "$OUT/default_diag.csv" --v2-runs data/v2/default_runs.csv --v2-truth data/v2/v2_truth.csv | tee "$OUT/default_scores.txt"
else
  if [[ "$MODE" == all ]]; then
    "$PYTHON" -m unittest discover -s tests -v
    "$PYTHON" src/run_batch.py --rounds 1 --wait 20 --max-failures 1 --output-csv "$OUT/runs.csv" --raw-dir "$OUT/raw"
  else
    for scenario in healthy-01 cpu-shortage-01 cluster-capacity-01 gang-unsat-01; do
      "$PYTHON" src/run_scenario.py "$scenario" --wait 20 --output-csv "$OUT/runs.csv" --raw-dir "$OUT/raw"
    done
  fi
  "$PYTHON" src/preprocess_dataset.py --runs-csv "$OUT/runs.csv" --raw-dir "$OUT/raw" --output "$OUT/clean_events.csv"
  "$PYTHON" src/baseline_detector.py --input "$OUT/runs.csv" --output "$OUT/baseline_confusion.csv"
  "$PYTHON" src/diagnoser.py --input "$OUT/runs.csv" --output "$OUT/diagnoses.csv"
  "$PYTHON" src/score_diagnoser.py --diag "$OUT/diagnoses.csv" --truth "$OUT/runs.csv" | tee "$OUT/scores.txt"
fi
printf '\nCompleted %s. Results: %s\n' "$MODE" "$OUT"
