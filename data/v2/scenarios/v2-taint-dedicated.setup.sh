#!/usr/bin/env bash
set -euo pipefail
kubectl taint nodes --all injected/dedicated=batch:NoSchedule --overwrite
