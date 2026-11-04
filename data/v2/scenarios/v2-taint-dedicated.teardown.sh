#!/usr/bin/env bash
set -euo pipefail
# Remove only this injected taint; running it twice is harmless.
nodes=$(kubectl get nodes -o 'jsonpath={range .items[*]}{.metadata.name}{" "}{range .spec.taints[?(@.key=="injected/dedicated")]}{.key}{end}{"\n"}{end}')
while read -r node taint; do
  if [[ "$taint" == "injected/dedicated" ]]; then
    kubectl taint node "$node" injected/dedicated-
  fi
done <<< "$nodes"
