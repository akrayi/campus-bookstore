"""Deploy the tested commit to an isolated local Kind cluster on the CI runner."""
import json
from pathlib import Path
import secrets
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
KUBE = ['kubectl', '--context', 'kind-campus-bookstore-ci', '--request-timeout=30s']


def run(*args, stdin=None):
    subprocess.run(args, cwd=ROOT, input=stdin, text=True, check=True)


def main():
    tag = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    for name, folder in [('product-service', 'product-service'), ('order-service', 'order-service'),
                         ('storefront', 'frontend')]:
        image = f'campus-bookstore/{name}:{tag}'
        run('docker', 'build', '-t', image, '-f', str(ROOT / folder / 'Dockerfile'),
            str(ROOT / 'frontend') if name == 'storefront' else str(ROOT))
        run('kind', 'load', 'docker-image', image, '--name', 'campus-bookstore-ci')
    run(*KUBE, 'apply', '-f', 'infra/network-policy-controller.yaml')
    run(*KUBE, '-n', 'kube-system', 'rollout', 'status', 'daemonset/kube-router', '--timeout=180s')
    run(*KUBE, 'apply', '-f', 'https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.9.1/components.yaml')
    run(*KUBE, '-n', 'kube-system', 'patch', 'deployment/metrics-server', '--type=json', '-p',
        json.dumps([{'op': 'add', 'path': '/spec/template/spec/containers/0/args/-',
                     'value': '--kubelet-insecure-tls'}]))
    run(*KUBE, '-n', 'kube-system', 'rollout', 'status', 'deployment/metrics-server', '--timeout=180s')
    run(*KUBE, 'apply', '-f', 'k8s/namespace.yaml')
    secret = {'apiVersion': 'v1', 'kind': 'Secret', 'metadata': {
        'name': 'orders-db-secret', 'namespace': 'campus-bookstore'},
        'stringData': {'POSTGRES_PASSWORD': secrets.token_hex(32)}}
    run(*KUBE, 'apply', '-f', '-', stdin=json.dumps(secret))
    documents = []
    for path in sorted((ROOT / 'k8s').glob('*.yaml')):
        text = path.read_text(encoding='utf-8-sig')
        for service in ('product-service', 'order-service', 'storefront'):
            text = text.replace(f'campus-bookstore/{service}:1.0', f'campus-bookstore/{service}:{tag}')
        documents.append(text)
    manifest = '\n---\n'.join(documents)
    run(*KUBE, 'apply', '--dry-run=server', '-f', '-', stdin=manifest)
    run(*KUBE, 'apply', '-f', '-', stdin=manifest)
    for service in ('orders-db', 'product-service', 'order-service', 'storefront'):
        run(*KUBE, '-n', 'campus-bookstore', 'rollout', 'status',
            'deployment/' + service, '--timeout=240s')
    # Give the firewall controller time to reconcile endpoint and policy changes.
    time.sleep(10)
    run(sys.executable, 'scripts/setup_monitoring.py', '--context', 'kind-campus-bookstore-ci')
    run(sys.executable, 'scripts/verify_demo.py', '--context', 'kind-campus-bookstore-ci', '--rolling', '--scaling')
    print(f'PASS: Kubernetes deployment, checkout, policies, RBAC, rolling restart and HPA for {tag}')


if __name__ == '__main__':
    main()
