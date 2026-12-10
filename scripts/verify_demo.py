"""Verify the complete local application and save current, secret-free evidence.

Creates one demo verification product/order. --rolling restarts Order Service safely.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlencode

from kubernetes_smoke import forwarded, request, checkout

ROOT = Path(__file__).resolve().parents[1]
KUBE = ['kubectl', '--context', 'docker-desktop', '--request-timeout=30s']


def monitoring(require_mesh=False):
    with forwarded(KUBE, 'monitoring', 'bookstore-monitoring-kube-prometheus', 9090) as base:
        deadline = time.monotonic() + 150
        while True:
            query = 'count(count by (service) (up{namespace="campus-bookstore",service=~"product-service|order-service"} == 1))'
            result = request(base, '/api/v1/query?' + urlencode({'query': query}))
            values = result.get('data', {}).get('result', [])
            if result.get('status') == 'success' and values and float(values[0]['value'][1]) == 2:
                break
            if time.monotonic() >= deadline:
                raise RuntimeError('Both API scrape targets must be UP in Prometheus.')
            time.sleep(5)
        metrics = request(base, '/api/v1/query?' + urlencode({
            'query': 'sum(bookstore_http_requests_total{namespace="campus-bookstore"})'}))
        values = metrics.get('data', {}).get('result', [])
        if not values or float(values[0]['value'][1]) <= 0:
            raise RuntimeError('API request metrics are missing.')
        if require_mesh:
            deadline = time.monotonic() + 120
            while True:
                mesh = request(base, '/api/v1/query?' + urlencode({'query':
                    'sum(istio_requests_total{connection_security_policy="mutual_tls",destination_service_namespace="campus-bookstore"})'}))
                values = mesh.get('data', {}).get('result', [])
                if values and float(values[0]['value'][1]) > 0:
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError('No observed Istio mutual TLS requests. Check sidecars and the Envoy PodMonitor.')
                time.sleep(5)
            print('PASS: Istio telemetry confirms service requests used mutual TLS')
    with forwarded(KUBE, 'monitoring', 'bookstore-loki', 3100) as base:
        deadline = time.monotonic() + 120
        while True:
            result = request(base, '/loki/api/v1/query_range?' + urlencode({
                'query': '{namespace="campus-bookstore"}', 'limit': '1',
                'start': str(time.time_ns() - 3600 * 10**9), 'end': str(time.time_ns())}))
            if result.get('status') == 'success' and result.get('data', {}).get('result'):
                break
            if time.monotonic() >= deadline:
                raise RuntimeError('Loki has no bookstore logs in the last hour. Check Alloy.')
            time.sleep(5)
    with forwarded(KUBE, 'monitoring', 'bookstore-monitoring-grafana', 80) as base:
        health = request(base, '/api/health')
        if health.get('database') != 'ok':
            raise RuntimeError('Grafana health check failed.')
    dashboard = json.loads(subprocess.check_output([*KUBE, '-n', 'monitoring', 'get',
        'configmap', 'bookstore-dashboard', '-o', 'json'], text=True))
    assert json.loads(dashboard['data']['bookstore.json'])['uid'] == 'campus-bookstore'
    print('PASS: both API targets UP, request metrics, recent Loki logs, Grafana health and dashboard ConfigMap')
    return {'api_targets_up': 2, 'api_metrics': True, 'recent_loki_logs': True,
            'grafana_healthy': True, 'dashboard_configmap': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--context', default='docker-desktop',
                        choices=['docker-desktop', 'kind-campus-bookstore-ci', 'campus-bookstore-azure'])
    parser.add_argument('--rolling', action='store_true')
    parser.add_argument('--scaling', action='store_true', help='Observe actual HPA scale-up (up to five minutes).')
    args = parser.parse_args()
    KUBE[2] = args.context
    path = ROOT / 'output/verification.json'
    path.parent.mkdir(exist_ok=True)
    evidence = {'checked_at': datetime.now(timezone.utc).isoformat(), 'context': args.context,
                'status': 'failed', 'scaling_observed': False}
    try:
        subprocess.run([sys.executable, 'scripts/verify_cluster.py', '--context', args.context], cwd=ROOT, check=True)
        evidence['infrastructure_verified'] = True
        evidence['checkout'] = checkout(KUBE, args.rolling)
        evidence['monitoring'] = monitoring(require_mesh=args.context == 'campus-bookstore-azure')
        if args.scaling:
            subprocess.run([sys.executable, 'scripts/demo_scaling.py', '--context', args.context], cwd=ROOT, check=True)
            evidence['scaling_observed'] = True
        workloads = json.loads(subprocess.check_output([*KUBE, '-n', 'campus-bookstore',
            'get', 'deployments', '-o', 'json'], text=True))
        evidence['images'] = {d['metadata']['name']: [c['image'] for c in d['spec']['template']['spec']['containers']]
                              for d in workloads['items']}
        if args.context == 'campus-bookstore-azure':
            argo = json.loads(subprocess.check_output([*KUBE, '-n', 'argocd', 'get',
                'application', 'campus-bookstore', '-o', 'json'], text=True))
            assert argo['status']['sync']['status'] == 'Synced', 'Argo CD is not Synced'
            assert argo['status']['health']['status'] == 'Healthy', 'Argo CD is not Healthy'
            evidence['argocd'] = {'sync': 'Synced', 'health': 'Healthy'}
            evidence['istio_mutual_tls_observed'] = True
        evidence['status'] = 'passed'
    except Exception as error:
        evidence['error'] = str(error)
        raise
    finally:
        path.write_text(json.dumps(evidence, indent=2) + '\n', encoding='utf-8')
        print(f'Evidence: {path} ({evidence["status"]})')


if __name__ == '__main__':
    main()
