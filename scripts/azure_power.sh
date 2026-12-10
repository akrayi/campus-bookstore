#!/usr/bin/env bash
# Stop/start only the intended AKS cluster; persistent storage and ACR remain billable.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
if [[ -f output/azure.env ]]; then source output/azure.env; fi
RESOURCE_GROUP=${RESOURCE_GROUP:-campus-bookstore-azure-rg}
AKS_NAME=${AKS_NAME:-campus-bookstore-aks}
AKS_CONTEXT=${AKS_CONTEXT:-campus-bookstore-azure}
case "${1:-}" in
  stop) az aks stop -g "$RESOURCE_GROUP" -n "$AKS_NAME" --output none ;;
  start)
    az aks start -g "$RESOURCE_GROUP" -n "$AKS_NAME" --output none
    az aks get-credentials -g "$RESOURCE_GROUP" -n "$AKS_NAME" --context "$AKS_CONTEXT" --overwrite-existing --output none
    kubectl --context "$AKS_CONTEXT" wait --for=condition=Ready nodes --all --timeout=600s
    ;;
  status) az aks show -g "$RESOURCE_GROUP" -n "$AKS_NAME" --query '{cluster:name,power:powerState.code,state:provisioningState}' -o table ;;
  *) echo 'Usage: bash scripts/azure_power.sh stop|start|status'; exit 2 ;;
esac
