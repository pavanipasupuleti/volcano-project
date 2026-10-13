#!/usr/bin/env bash
set -euo pipefail
# Select only nodes with the injected taint so a second teardown is harmless.
nodes=$(kubectl get nodes -o 'jsonpath={range .items[*]}{.metadata.name}{" "}{range .spec.taints[?(@.key=="injected/fault")]}{.key}{end}{"\n"}{end}')
while read -r node taint; do
  if [[ "$taint" == "injected/fault" ]]; then
    kubectl taint node "$node" injected/fault-
  fi
done <<< "$nodes"
