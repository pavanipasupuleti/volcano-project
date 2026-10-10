#!/usr/bin/env bash
set -u
cd "$(dirname "$0")/.."
N=${1:-3}
case "$N" in
  ''|*[!0-9]*|0) echo "Usage: $0 [positive number of repetitions]"; exit 2 ;;
esac

mkdir -p logs
failures=0
BATCH_ID=$(date +%m%d%H%M)

cleanup_taint() { bash scenarios/taint-01.teardown.sh >/dev/null 2>&1 || true; }
trap cleanup_taint EXIT
trap 'echo "Interrupted"; exit 130' INT TERM

SCENARIOS=(
  "healthy-01:healthy"
  "cpu-shortage-01:insufficient_cpu"
  "memory-shortage-01:insufficient_memory"
  "cluster-capacity-01:exceeds_cluster_capacity"
  "selector-mismatch-01:node_selector_mismatch"
  "taint-01:untolerated_taint"
  "gang-unsat-01:gang_min_available"
)

for r in $(seq 1 "$N"); do
  echo "=== Round $r of $N ==="
  for item in "${SCENARIOS[@]}"; do
    name=${item%%:*}
    truth=${item##*:}
    rid="${name}_r${r}_${BATCH_ID}"
    echo ">>> $rid"

    setup_ok=1
    if [ -f "scenarios/${name}.setup.sh" ]; then
      if ! bash "scenarios/${name}.setup.sh" > "logs/setup_${rid}.log" 2>&1; then
        echo "SETUP FAILED: $rid"; failures=$((failures + 1)); setup_ok=0
      fi
    fi

    if [ "$setup_ok" -eq 1 ]; then
      if ! python3 framework/run_scenario.py "scenarios/${name}.yaml" "$truth" "$rid" \
          > "logs/batch_${rid}.log" 2>&1; then
        echo "RUN FAILED: $rid (see logs/batch_${rid}.log)"; failures=$((failures + 1))
      fi
    fi

    if [ -f "scenarios/${name}.teardown.sh" ]; then
      if ! bash "scenarios/${name}.teardown.sh" > "logs/teardown_${rid}.log" 2>&1; then
        echo "TEARDOWN FAILED: $rid"; failures=$((failures + 1))
      fi
    fi

    if [ "$failures" -ge 5 ]; then
      echo "Too many failures ($failures). Stopping."; exit 1
    fi
  done
done

echo "Batch finished. Failed operations: $failures"
[ "$failures" -eq 0 ]
