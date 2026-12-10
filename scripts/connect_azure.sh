#!/usr/bin/env bash
# Reconnect from a new/ephemeral Cloud Shell session without provisioning resources.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
RESOURCE_GROUP=${RESOURCE_GROUP:-campus-bookstore-azure-rg}
AKS_NAME=${AKS_NAME:-campus-bookstore-aks}
IDENTITY_NAME=${IDENTITY_NAME:-bookstore-github-publisher}
AKS_CONTEXT=campus-bookstore-azure
SUBSCRIPTION_ID=$(az account show --query id -o tsv)
TENANT_ID=$(az account show --query tenantId -o tsv)
LOCATION=$(az aks show -g "$RESOURCE_GROUP" -n "$AKS_NAME" --query location -o tsv)
ISTIO_REVISION=$(az aks show -g "$RESOURCE_GROUP" -n "$AKS_NAME" --query 'serviceMeshProfile.istio.revisions[0]' -o tsv)
ACR_NAME=${ACR_NAME:-bookstore${SUBSCRIPTION_ID//-/}}
ACR_NAME=${ACR_NAME:0:45}
AZURE_CLIENT_ID=$(az identity show -g "$RESOURCE_GROUP" -n "$IDENTITY_NAME" --query clientId -o tsv)
az acr show -g "$RESOURCE_GROUP" -n "$ACR_NAME" --output none
az aks get-credentials -g "$RESOURCE_GROUP" -n "$AKS_NAME" --context "$AKS_CONTEXT" --overwrite-existing --output none
mkdir -p output
{
  printf 'export RESOURCE_GROUP=%q\n' "$RESOURCE_GROUP"
  printf 'export AKS_NAME=%q\n' "$AKS_NAME"
  printf 'export AKS_CONTEXT=%q\n' "$AKS_CONTEXT"
  printf 'export LOCATION=%q\n' "$LOCATION"
  printf 'export AZURE_ACR_NAME=%q\n' "$ACR_NAME"
  printf 'export AZURE_CLIENT_ID=%q\n' "$AZURE_CLIENT_ID"
  printf 'export AZURE_TENANT_ID=%q\n' "$TENANT_ID"
  printf 'export AZURE_SUBSCRIPTION_ID=%q\n' "$SUBSCRIPTION_ID"
  printf 'export AKS_ISTIO_REVISION=%q\n' "$ISTIO_REVISION"
} > output/azure.env
printf 'Reconnected to existing Azure resources. Run: source output/azure.env\n'
