#!/usr/bin/env bash
# Run only after the first Azure image publishing job has updated the GitOps manifest.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
: "${AKS_CONTEXT:?Run source output/azure.env first}"
if grep -q 'example.azurecr.io\|awaiting-first-release' deploy/azure/app/application.yaml; then
  echo 'First run Bookstore CI with Azure variables enabled, then git pull --ff-only. Placeholder images cannot be deployed.'; exit 1
fi
kubectl --context "$AKS_CONTEXT" create namespace argocd --dry-run=client -o yaml | kubectl --context "$AKS_CONTEXT" apply -f -
kubectl --context "$AKS_CONTEXT" apply --server-side -n argocd \
  -f https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.6/manifests/install.yaml
# Argo CD remains ClusterIP-only. Cloud Shell provides the authenticated HTTPS
# browser endpoint; HTTP is used only for the forwarded in-cluster UI connection.
kubectl --context "$AKS_CONTEXT" -n argocd patch configmap argocd-cmd-params-cm --type merge \
  -p '{"data":{"server.insecure":"true"}}'
kubectl --context "$AKS_CONTEXT" -n argocd rollout restart deployment/argocd-server
kubectl --context "$AKS_CONTEXT" -n argocd rollout status statefulset/argocd-application-controller --timeout=300s
kubectl --context "$AKS_CONTEXT" -n argocd rollout status deployment/argocd-repo-server --timeout=300s
kubectl --context "$AKS_CONTEXT" -n argocd rollout status deployment/argocd-server --timeout=300s
kubectl --context "$AKS_CONTEXT" apply -f deploy/azure/argocd/application.yaml
printf 'Argo CD installed. Wait for the campus-bookstore application to become Synced and Healthy.\n'
printf 'Watch: kubectl --context %s -n argocd get application campus-bookstore -w\n' "$AKS_CONTEXT"
