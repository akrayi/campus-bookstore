"""Read-only infrastructure checks. Exits nonzero for an unenforced policy."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
KUBE = ['kubectl', '--context', 'docker-desktop', '--request-timeout=20s']


def out(*args):
    return subprocess.check_output([*KUBE, *args], cwd=ROOT, text=True).strip()


def probe(deployment, host, port, allowed):
    # Istio accepts an intercepted TCP connect locally even when the destination
    # is blocked. Check a real protocol response instead of connect_ex alone.
    script = f"""import socket,sys,http.client
host={host!r}
port={port!r}
socket.getaddrinfo(host,port)
reachable=False
try:
    if port == 5432:
        import struct
        with socket.create_connection((host,port),timeout=5) as conn:
            conn.settimeout(5)
            conn.sendall(struct.pack('!II',8,80877103))
            reachable=conn.recv(1) in (b'S',b'N')
    else:
        conn=http.client.HTTPConnection(host,port,timeout=5)
        try:
            conn.request('GET','/health')
            reachable=conn.getresponse().status == 200
        finally:
            conn.close()
except (OSError,http.client.HTTPException):
    reachable=False
print('reachable' if reachable else 'blocked')
sys.exit(0 if reachable == {allowed!r} else 1)
"""
    out('exec', '-n', 'campus-bookstore', f'deployment/{deployment}', '-c', deployment,
        '--', 'python', '-c', script)
    print(f'PASS: {deployment} -> {host}:{port}: {"allowed" if allowed else "blocked"}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--context', default='docker-desktop',
                        choices=['docker-desktop', 'kind-campus-bookstore-ci', 'campus-bookstore-azure'])
    args = parser.parse_args()
    KUBE[2] = args.context
    deployments = json.loads(out('get', 'deployments', '-n', 'campus-bookstore', '-o', 'json'))
    names = {d['metadata']['name'] for d in deployments['items']}
    assert {'storefront', 'product-service', 'order-service', 'orders-db'} <= names
    for d in deployments['items']:
        assert d['status'].get('availableReplicas', 0) >= 1, d['metadata']['name']
    print('PASS: all four deployments available')
    catalog = json.loads(out('exec', '-n', 'campus-bookstore', 'deployment/storefront',
                             '--', 'wget', '-q', '-O-', 'http://127.0.0.1:8080/api/products'))
    assert isinstance(catalog.get('products'), list)
    print('PASS: Kubernetes storefront proxies a real catalog response')
    health = json.loads(out('exec', '-n', 'campus-bookstore', 'deployment/storefront', '-c', 'storefront',
                            '--', 'wget', '-q', '-O-', 'http://order-service:5002/health'))
    assert health['status'] == 'ok'
    print('PASS: storefront reaches the healthy Order Service')
    assert out('auth', 'can-i', 'list', 'pods', '-n', 'campus-bookstore',
               '--as=system:serviceaccount:campus-bookstore:bookstore-reader') == 'yes'
    result = subprocess.run([*KUBE, 'auth', 'can-i', 'delete', 'pods', '-n', 'campus-bookstore',
                             '--as=system:serviceaccount:campus-bookstore:bookstore-reader'],
                            capture_output=True, text=True)
    assert result.stdout.strip() == 'no'
    print('PASS: RBAC allows list and denies delete')
    probe('order-service', 'orders-db', 5432, True)
    probe('order-service', 'product-service', 5001, True)
    probe('product-service', 'orders-db', 5432, False)
    probe('product-service', 'order-service', 5002, False)
    deadline = time.monotonic() + 180
    while True:
        hpa = json.loads(out('get', 'hpa', 'order-service-hpa', '-n', 'campus-bookstore', '-o', 'json'))
        if any(c['type'] == 'ScalingActive' and c['status'] == 'True'
               for c in hpa.get('status', {}).get('conditions', [])):
            break
        if time.monotonic() >= deadline:
            raise RuntimeError('HPA has no live CPU metrics after 180 seconds.')
        time.sleep(5)
    print('PASS: HPA has live resource metrics')


if __name__ == '__main__':
    main()
