#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
: "${AKS_CONTEXT:?Set AKS_CONTEXT to the Azure cluster context}"
kubectl --context "$AKS_CONTEXT" apply -f infra/monitoring-namespace.yaml
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts --force-update
helm repo add grafana https://grafana.github.io/helm-charts --force-update
helm repo update
helm upgrade --install bookstore-monitoring prometheus-community/kube-prometheus-stack --version 93.9.0 \
  --kube-context "$AKS_CONTEXT" -n monitoring -f deploy/azure/monitoring-values.yaml --wait --timeout 10m
kubectl --context "$AKS_CONTEXT" apply -f deploy/azure/loki.yaml
helm upgrade --install bookstore-alloy grafana/alloy --version 1.16.0 \
  --kube-context "$AKS_CONTEXT" -n monitoring -f monitoring/alloy-values.yaml --wait --timeout 5m
kubectl --context "$AKS_CONTEXT" apply -f monitoring/service-monitors.yaml -f monitoring/dashboard.yaml \
  -f deploy/azure/istio-pod-monitor.yaml
kubectl --context "$AKS_CONTEXT" -n monitoring rollout status deployment/bookstore-loki --timeout=300s
