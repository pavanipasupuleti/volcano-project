#!/usr/bin/env bash
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-.venv/bin/python}"
export PYTHONDONTWRITEBYTECODE=1
STEP="${1:?Step required}"
case "$STEP" in prepare|run|validate|baseline|diagnose|score) ;; *) echo 'Use make help.' >&2; exit 2 ;; esac
if [[ -f LIVE_EXPERIMENTS_PAUSED ]]; then
  case "${MODE:-${STEP:-}}" in all|demo|check|run)
    echo 'Live experiments are paused pending safety review.' >&2; exit 1 ;;
  esac
fi
mkdir -p outputs
if ! mkdir outputs/.steps-lock 2>/dev/null; then
  echo 'Another step is running. Wait for it to finish.' >&2; exit 1
fi
cleanup() {
  rmdir outputs/.steps-lock
}
trap cleanup EXIT
if [[ "$STEP" == prepare ]]; then
  OUT=$(mktemp -d "$PWD/outputs/steps.XXXXXX")
  printf '%s\n' "$OUT" > outputs/.current-steps-run
  printf 'Prepared: %s\nNext: make run\n' "$OUT"
  exit 0
fi
if [[ ! -f outputs/.current-steps-run ]]; then
  echo 'First run: make prepare' >&2; exit 1
fi
IFS= read -r OUT < outputs/.current-steps-run
case "$OUT" in "$PWD"/outputs/steps.*) ;; *) echo 'Invalid output selection. Run make prepare.' >&2; exit 1 ;; esac
[[ -d "$OUT" ]] || { echo 'Output folder missing. Run make prepare.' >&2; exit 1; }
printf 'Using: %s\n' "$OUT"
exec > >(tee -a "$OUT/$STEP.log") 2>&1
if [[ "$STEP" == run ]]; then
  if [[ -e "$OUT/runs.csv" || -d "$OUT/raw" ]]; then
    echo 'This folder already contains an experiment. Run make prepare for a new run.' >&2; exit 1
  fi
  bash scripts/project.sh check
  "$PYTHON" src/run_batch.py --context "$VOLCANO_CONTEXT" --namespace "$VOLCANO_NAMESPACE" --rounds 1 --wait 20 --max-failures 1 --output-csv "$OUT/runs.csv" --raw-dir "$OUT/raw"
else
  [[ -f "$OUT/runs.csv" ]] || { echo 'Run make run first.' >&2; exit 1; }
  # Refuse incomplete/failed experiments before reporting any scores.
  "$PYTHON" - "$OUT/runs.csv" <<'PY'
import csv,sys
sys.path.insert(0,'src')
import config
with open(sys.argv[1]) as f: rows=list(csv.DictReader(f))
expected={s.name for s in config.load_catalog()}
if len(rows)!=len(expected) or {r['scenario'] for r in rows}!=expected or any(r['run_error'] or r['cleanup_error'] for r in rows):
    sys.exit('The seven-scenario run is incomplete or contains errors. Inspect run.log; prepare a new run after resolving the failure.')
PY
  case "$STEP" in
    validate)
      "$PYTHON" src/preprocess_dataset.py --runs-csv "$OUT/runs.csv" --raw-dir "$OUT/raw" --output "$OUT/clean_events.csv" ;;
    baseline)
      "$PYTHON" src/baseline_detector.py --input "$OUT/runs.csv" --output "$OUT/baseline_confusion.csv" ;;
    diagnose)
      "$PYTHON" src/diagnoser.py --input "$OUT/runs.csv" --output "$OUT/diagnoses.csv"
      cat "$OUT/diagnoses.csv" ;;
    score)
      [[ -f "$OUT/diagnoses.csv" ]] || { echo 'Run make diagnose first.' >&2; exit 1; }
      "$PYTHON" src/score_diagnoser.py --diag "$OUT/diagnoses.csv" --truth "$OUT/runs.csv" | tee "$OUT/scores.txt" ;;
  esac
fi
printf '\nFinished %s. Outputs: %s\n' "$STEP" "$OUT"
