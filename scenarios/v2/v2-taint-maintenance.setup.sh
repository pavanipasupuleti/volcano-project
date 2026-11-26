#!/usr/bin/env bash
set -euo pipefail
kubectl taint nodes --all injected/maintenance=true:NoSchedule --overwrite
