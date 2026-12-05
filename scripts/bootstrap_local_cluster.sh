#!/usr/bin/env bash
# Recreate the pinned local kind + Volcano + KWOK scheduling environment.
# Preview is the default. It never deletes an existing cluster.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONTEXT="kind-volcano-project"
CLUSTER="volcano-project"
VOLCANO_MANIFEST="https://raw.githubusercontent.com/volcano-sh/volcano/v1.15.3/installer/volcano-development.yaml"
KWOK_RELEASE="https://github.com/kubernetes-sigs/kwok/releases/download/v0.7.0"
MODE="review"

if [[ "${1:-}" == "--execute" ]]; then MODE="execute"
elif [[ "${1:-}" != "--review" && -n "${1:-}" ]]; then
  echo "Usage: $0 [--review|--execute]" >&2; exit 2
fi

required=(docker kind kubectl)
for tool in "${required[@]}"; do
  command -v "$tool" >/dev/null || { echo "Missing required command: $tool" >&2; exit 1; }
done

if [[ "$MODE" == "review" ]]; then
  cat <<PLAN
Preview only; no cluster changes made.

Pinned stack:
  kind v0.33.0; Kubernetes node image v1.34.11 (digest in deploy/kind-volcano.yaml)
  Volcano v1.15.3; KWOK controller v0.7.0

Execution would:
  1. Create '$CLUSTER' from deploy/kind-volcano.yaml.
  2. Apply the Volcano v1.15.3 release manifest and this repository's scheduler config.
  3. Install KWOK v0.7.0 and its pinned default fast stages.
  4. Apply the hostname-safe KWOK initialization Stage and three simulated nodes.
  5. Wait for Volcano, KWOK, and all configured nodes to become Ready.

To execute on a clean machine, run: $0 --execute
PLAN
  exit 0
fi

if kind get clusters | grep -Fxq "$CLUSTER"; then
  echo "Refusing to modify existing kind cluster '$CLUSTER'. This bootstrap is for a clean cluster." >&2
  echo "Use the existing cluster runbook instead; this script never deletes clusters." >&2
  exit 1
fi

kind_version="$(kind version | awk '{print $2}')"
[[ "$kind_version" == "v0.33.0" ]] || { echo "Expected kind v0.33.0; found $kind_version" >&2; exit 1; }
kubectl_version="$(kubectl version --client --output=yaml | awk '/gitVersion:/ {print $2; exit}')"
[[ "$kubectl_version" == "v1.34.1" ]] || { echo "Expected kubectl v1.34.1; found $kubectl_version" >&2; exit 1; }
docker_version="$(docker version --format '{{.Server.Version}}')"
[[ "$docker_version" == "28.5.1" ]] || { echo "Expected Docker Engine 28.5.1; found $docker_version" >&2; exit 1; }
machine="$(uname -m)"
[[ "$machine" == "arm64" || "$machine" == "aarch64" ]] || { echo "The checked-in KWOK node manifest targets arm64; found $machine" >&2; exit 1; }
docker info >/dev/null

kind create cluster --config "$ROOT/deploy/kind-volcano.yaml"
kubectl --context "$CONTEXT" apply -f "$VOLCANO_MANIFEST"
kubectl --context "$CONTEXT" create configmap volcano-scheduler-configmap \
  --namespace volcano-system \
  --from-file=volcano-scheduler.conf="$ROOT/deploy/volcano-scheduler.conf" \
  --dry-run=client -o yaml | kubectl --context "$CONTEXT" apply -f -
kubectl --context "$CONTEXT" rollout status deployment/volcano-scheduler -n volcano-system --timeout=180s
kubectl --context "$CONTEXT" rollout status deployment/volcano-controllers -n volcano-system --timeout=180s
kubectl --context "$CONTEXT" rollout status deployment/volcano-admission -n volcano-system --timeout=180s

kubectl --context "$CONTEXT" apply -f "$KWOK_RELEASE/kwok.yaml"
kubectl --context "$CONTEXT" apply -f "$KWOK_RELEASE/stage-fast.yaml"
kubectl --context "$CONTEXT" apply -f "$ROOT/deploy/kwok-node-initialize.json"
kubectl --context "$CONTEXT" apply -f "$ROOT/deploy/kwok-nodes.yaml"
kubectl --context "$CONTEXT" rollout status deployment/kwok-controller -n kube-system --timeout=180s
for node in kwok-node-0 kwok-node-1 kwok-node-2; do
  kubectl --context "$CONTEXT" wait --for=condition=Ready "node/$node" --timeout=120s
done
kubectl --context "$CONTEXT" get nodes -o wide
printf '\nPinned local scheduling environment is ready.\n'
