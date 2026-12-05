#!/usr/bin/env bash
# Compatibility entry point; execution is delegated to maintained Make targets.
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"
export PYTHONDONTWRITEBYTECODE=1
case "${1:---offline}" in
  --offline) make test; make evaluate ;;
  --live) make recovery-smoke CASE="${CASE:-mixed}" ;;
  *) echo 'Usage: bash review/demo.sh [--offline|--live]' >&2; exit 2 ;;
esac
