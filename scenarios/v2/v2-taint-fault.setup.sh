#!/usr/bin/env bash
set -euo pipefail
kubectl taint nodes --all injected/fault=true:NoSchedule --overwrite
