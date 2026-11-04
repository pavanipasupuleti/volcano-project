#!/usr/bin/env bash
set -euo pipefail
# Remove only this injected taint; running it twice is harmless.
nodes=$(kubectl get nodes -o 'jsonpath={range .items[*]}{.metadata.name}{" "}{range .spec.taints[?(@.key=="injected/maintenance")]}{.key}{end}{"\n"}{end}')
while read -r node taint; do
  if [[ "$taint" == "injected/maintenance" ]]; then
    kubectl taint node "$node" injected/maintenance-
  fi
done <<< "$nodes"
