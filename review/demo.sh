#!/usr/bin/env bash
set -euo pipefail
PROJECT='/Users/pavanipasupuleti/volcano-project'
PY="$PROJECT/.venv/bin/python"
export PYTHONDONTWRITEBYTECODE=1
cd "$PROJECT"
MODE="${1:---offline}"
if [[ "$MODE" != '--offline' && "$MODE" != '--live' ]]; then
  echo 'Usage: bash demo.sh [--offline|--live]'; exit 2
fi
DEMO_DIR=$(mktemp -d /private/tmp/volcano-demo.XXXXXX)
printf 'Evidence and reports: %s\n' "$DEMO_DIR"
if [[ "$MODE" == '--offline' ]]; then
  "$PY" -m unittest discover -s tests -v
  "$PY" src/preprocess_dataset.py --output "$DEMO_DIR/clean_events.csv"
  "$PY" src/baseline_detector.py --output "$DEMO_DIR/baseline_confusion.csv"
  "$PY" src/diagnoser.py --input data/processed/v1_evidence.csv --output "$DEMO_DIR/v1_diag.csv"
  "$PY" src/score_diagnoser.py --diag "$DEMO_DIR/v1_diag.csv" --truth data/processed/v1_truth.csv | tee "$DEMO_DIR/v1_scores.txt"
  "$PY" src/diagnoser.py --input data/v2/v2_runs.csv --output "$DEMO_DIR/v2_diag.csv"
  "$PY" src/score_diagnoser.py --diag "$DEMO_DIR/v2_diag.csv" --v2-runs data/v2/v2_runs.csv --v2-truth data/v2/v2_truth.csv | tee "$DEMO_DIR/v2_scores.txt"
  "$PY" src/diagnoser.py --input data/v2/default_runs.csv --output "$DEMO_DIR/default_diag.csv"
  "$PY" src/score_diagnoser.py --diag "$DEMO_DIR/default_diag.csv" --v2-runs data/v2/default_runs.csv --v2-truth data/v2/v2_truth.csv | tee "$DEMO_DIR/default_scores.txt"
else
  if [[ "$(kubectl config current-context)" != 'kind-volcano-project' ]]; then
    echo 'Select the dedicated kind-volcano-project context before running the live demo.'; exit 1
  fi
  kubectl get nodes --request-timeout=10s
  kubectl get deployments -n volcano-system --request-timeout=10s
  kubectl get deployment kwok-controller -n kube-system --request-timeout=10s
  for scenario in healthy-01 cpu-shortage-01 cluster-capacity-01 gang-unsat-01; do
    "$PY" src/run_scenario.py "$scenario" --wait 20 --output-csv "$DEMO_DIR/runs.csv" --raw-dir "$DEMO_DIR/raw"
  done
  "$PY" src/diagnoser.py --input "$DEMO_DIR/runs.csv" --output "$DEMO_DIR/diagnoses.csv"
  "$PY" - "$DEMO_DIR" <<'PY'
import csv,sys
from pathlib import Path
p=Path(sys.argv[1])
with (p/'runs.csv').open() as f:runs=list(csv.DictReader(f))
with (p/'diagnoses.csv').open() as f:diags={r['run_id']:r for r in csv.DictReader(f)}
print('\nSCENARIO                    SCHEDULED  DIAGNOSIS                    MATCH')
for r in runs:
 d=diags[r['run_id']]
 print(f"{r['scenario']:<27} {r['scheduled']:<10} {d['diagnosed_primary']:<28} {d['diagnosed_primary']==r['injected_cause']}")
 print('  Reason:',d['reason'])
print('The true injected cause is used only for comparison after prediction.')
PY
fi
printf '\nFinished. Outputs retained at: %s\n' "$DEMO_DIR"
