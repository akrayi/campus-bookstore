#!/usr/bin/env bash
# Run in Azure Cloud Shell (Bash), after selecting the intended student subscription.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
for tool in az kubectl helm python3; do command -v "$tool" >/dev/null || { echo "Missing tool: $tool"; exit 1; }; done
SUBSCRIPTION_ID=$(az account show --query id -o tsv)
TENANT_ID=$(az account show --query tenantId -o tsv)
LOCATION=${LOCATION:-canadaeast}
RESOURCE_GROUP=${RESOURCE_GROUP:-campus-bookstore-azure-rg}
AKS_NAME=${AKS_NAME:-campus-bookstore-aks}
ACR_NAME=${ACR_NAME:-bookstore${SUBSCRIPTION_ID//-/}}
ACR_NAME=${ACR_NAME:0:45}
IDENTITY_NAME=${IDENTITY_NAME:-bookstore-github-publisher}
NODE_SIZE=${NODE_SIZE:-Standard_D4s_v3}
NODE_COUNT=${NODE_COUNT:-1}
if ! [[ "$NODE_COUNT" =~ ^[0-9]+$ ]] || ((NODE_COUNT < 1)); then
  echo 'Use a positive node count and check regional/family vCPU quota first.'; exit 1
fi
printf 'Selected subscription: %s\nRegion: %s\nNode pool: %s x %s\n' "$SUBSCRIPTION_ID" "$LOCATION" "$NODE_COUNT" "$NODE_SIZE"
az vm list-usage -l "$LOCATION" --query "[?name.value=='cores' || name.value=='standardDSv3Family'].{quota:name.localizedValue,used:currentValue,limit:limit}" -o table
# Quota checks run before creating billable resources. Azure also validates SKU availability.
QUOTA_JSON=$(az vm list-usage -l "$LOCATION" -o json)
export QUOTA_JSON NODE_COUNT NODE_SIZE
python3 - <<'PY'
import json, os
rows=json.loads(os.environ['QUOTA_JSON'])
# These supported four-vCPU lab sizes map to different subscription quotas.
families={'Standard_D4s_v3':'standarddsv3family',
          'Standard_D4s_v5':'standarddsv5family',
          'Standard_D4as_v5':'standarddasv5family'}
size=os.environ['NODE_SIZE']
if size in families:
    required=int(os.environ['NODE_COUNT'])*4
    limits={row['name']['value'].lower():row for row in rows}
    for name in ('cores',families[size]):
        if name not in limits:
            raise SystemExit(f'Quota not reported for {name}; inspect subscription quota before retrying.')
        row=limits[name]
        available=int(row['limit'])-int(row['currentValue'])
        if available < required:
            raise SystemExit(f"Not enough {row['name']['localizedValue']} quota: {available} available, {required} required. Choose a region/SKU with quota or request quota before retrying.")
else:
    raise SystemExit('Choose a verified four-vCPU lab SKU: '+', '.join(families))

PY
unset QUOTA_JSON
for provider in Microsoft.ContainerService Microsoft.ContainerRegistry Microsoft.ManagedIdentity Microsoft.Compute Microsoft.Network Microsoft.Storage; do
  az provider register --namespace "$provider" --wait --output none
done
az group create -n "$RESOURCE_GROUP" -l "$LOCATION" --tags project=campus-bookstore purpose=student-demo --output none
if ! az acr show -g "$RESOURCE_GROUP" -n "$ACR_NAME" --output none 2>/dev/null; then
  az acr create -g "$RESOURCE_GROUP" -n "$ACR_NAME" -l "$LOCATION" --sku Basic --admin-enabled false --output none
fi
ACR_ID=$(az acr show -g "$RESOURCE_GROUP" -n "$ACR_NAME" --query id -o tsv)
if ! az aks show -g "$RESOURCE_GROUP" -n "$AKS_NAME" --output none 2>/dev/null; then
  az aks create -g "$RESOURCE_GROUP" -n "$AKS_NAME" -l "$LOCATION" --tier free \
    --node-count "$NODE_COUNT" --node-vm-size "$NODE_SIZE" --node-osdisk-size 32 --node-osdisk-type Managed \
    --network-plugin azure --network-plugin-mode overlay --network-dataplane cilium \
    --enable-managed-identity --attach-acr "$ACR_ID" --enable-asm --generate-ssh-keys --output none
else
  if [[ $(az aks show -g "$RESOURCE_GROUP" -n "$AKS_NAME" --query powerState.code -o tsv) == Stopped ]]; then
    az aks start -g "$RESOURCE_GROUP" -n "$AKS_NAME" --output none
  fi
  az aks update -g "$RESOURCE_GROUP" -n "$AKS_NAME" --attach-acr "$ACR_ID" --output none
  if [[ $(az aks show -g "$RESOURCE_GROUP" -n "$AKS_NAME" --query serviceMeshProfile.mode -o tsv) != Istio ]]; then
    az aks mesh enable -g "$RESOURCE_GROUP" -n "$AKS_NAME" --output none
  fi
fi
az aks mesh enable-ingress-gateway -g "$RESOURCE_GROUP" -n "$AKS_NAME" --ingress-gateway-type external --output none
ISTIO_REVISION=$(az aks show -g "$RESOURCE_GROUP" -n "$AKS_NAME" --query 'serviceMeshProfile.istio.revisions[0]' -o tsv)
[[ "$ISTIO_REVISION" =~ ^asm-[0-9]+-[0-9]+$ ]] || { echo 'Cannot determine the active Istio revision.'; exit 1; }
AKS_CONTEXT=campus-bookstore-azure
az aks get-credentials -g "$RESOURCE_GROUP" -n "$AKS_NAME" --context "$AKS_CONTEXT" --overwrite-existing --output none
kubectl --context "$AKS_CONTEXT" wait --for=condition=Ready nodes --all --timeout=300s
# Preserve credentials if this setup is repeated. Never print database passwords.
kubectl --context "$AKS_CONTEXT" create namespace campus-bookstore --dry-run=client -o yaml | kubectl --context "$AKS_CONTEXT" apply -f -
if ! kubectl --context "$AKS_CONTEXT" -n campus-bookstore get secret orders-db-secret >/dev/null 2>&1; then
  if kubectl --context "$AKS_CONTEXT" -n campus-bookstore get pvc orders-db-data >/dev/null 2>&1; then
    echo 'Existing orders volume has no credentials. Restore its original Secret before continuing.'; exit 1
  fi
  python3 - <<'PY' | kubectl --context "$AKS_CONTEXT" apply -f -
import json,secrets
print(json.dumps({'apiVersion':'v1','kind':'Secret','metadata':{'name':'orders-db-secret','namespace':'campus-bookstore'},'type':'Opaque','stringData':{'POSTGRES_PASSWORD':secrets.token_hex(32)}}))
PY
fi
az identity create -g "$RESOURCE_GROUP" -n "$IDENTITY_NAME" -l "$LOCATION" --output none
AZURE_CLIENT_ID=$(az identity show -g "$RESOURCE_GROUP" -n "$IDENTITY_NAME" --query clientId -o tsv)
PRINCIPAL_ID=$(az identity show -g "$RESOURCE_GROUP" -n "$IDENTITY_NAME" --query principalId -o tsv)
ROLE_COUNT=$(az role assignment list --scope "$ACR_ID" --query "length([?principalId=='$PRINCIPAL_ID' && roleDefinitionName=='AcrPush'])" -o tsv)
if [[ "$ROLE_COUNT" == 0 ]]; then
  az role assignment create --assignee-object-id "$PRINCIPAL_ID" --assignee-principal-type ServicePrincipal --role AcrPush --scope "$ACR_ID" --output none
fi
# Match the actual immutable-ID subject issued by GitHub for this repository.
GITHUB_OIDC_SUBJECT=${GITHUB_OIDC_SUBJECT:-repo:akrayi@217090538/campus-bookstore@1469396583:ref:refs/heads/master}
EXISTING_SUBJECT=$(az identity federated-credential show -g "$RESOURCE_GROUP" --identity-name "$IDENTITY_NAME" \
  -n github-master --query subject -o tsv 2>/dev/null || true)
if [[ -z "$EXISTING_SUBJECT" ]]; then
  az identity federated-credential create -g "$RESOURCE_GROUP" --identity-name "$IDENTITY_NAME" -n github-master \
    --issuer https://token.actions.githubusercontent.com --subject "$GITHUB_OIDC_SUBJECT" \
    --audiences api://AzureADTokenExchange --output none
elif [[ "$EXISTING_SUBJECT" != "$GITHUB_OIDC_SUBJECT" ]]; then
  az identity federated-credential update -g "$RESOURCE_GROUP" --identity-name "$IDENTITY_NAME" -n github-master \
    --subject "$GITHUB_OIDC_SUBJECT" --output none
fi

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
printf '\nAdd these GitHub repository Actions VARIABLES (not secrets):\n'
printf 'ENABLE_AZURE_DEPLOY=true\nAZURE_ACR_NAME=%s\nAZURE_CLIENT_ID=%s\nAZURE_TENANT_ID=%s\nAZURE_SUBSCRIPTION_ID=%s\nAKS_ISTIO_REVISION=%s\n' \
  "$ACR_NAME" "$AZURE_CLIENT_ID" "$TENANT_ID" "$SUBSCRIPTION_ID" "$ISTIO_REVISION"
printf '\nInfrastructure ready. Next: configure GitHub variables, run CI, then bootstrap Argo CD.\n'
