"""Real checkout, database and rolling-restart checks against a local cluster.

Creates one clearly named verification product and order; never deletes existing data.
"""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import socket
import subprocess
import time
import threading
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def forwarded(kube, namespace, service, target):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen([*kube, '-n', namespace, 'port-forward',
                                'svc/' + service, f'{port}:{target}', '--address=127.0.0.1'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f'http://127.0.0.1:{port}'
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                with socket.create_connection(('127.0.0.1', port), timeout=1):
                    break
            except OSError:
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f'Cannot forward {namespace}/{service}')
                time.sleep(0.25)
        yield base
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def request(base, path, payload=None):
    req = Request(base + path, data=None if payload is None else json.dumps(payload).encode(),
                  headers={'Content-Type': 'application/json'})
    with urlopen(req, timeout=20) as response:
        return json.load(response)


def verify_continuous_receipt(base, path, expected, rollout, interval=0.25):
    stop = threading.Event()
    started = threading.Event()
    errors = []
    samples = []

    def observe():
        while not stop.is_set():
            try:
                saved = request(base, path)
                if saved != expected:
                    raise RuntimeError('Receipt contents changed during rollout')
                samples.append(1)
            except Exception as error:
                errors.append(str(error))
            finally:
                started.set()
            stop.wait(interval)

    observer = threading.Thread(target=observe, daemon=True)
    observer.start()
    try:
        if not started.wait(timeout=25):
            raise RuntimeError('Receipt availability observer did not start')
        if errors:
            raise RuntimeError('Receipt unavailable before rollout: ' + errors[0])
        rollout()
    finally:
        stop.set()
        observer.join(timeout=25)
    if observer.is_alive():
        raise RuntimeError('Receipt observer did not finish')
    if errors:
        raise RuntimeError(f'Receipt availability failed during rollout ({len(errors)} errors): ' + errors[0])
    return len(samples)


def checkout(kube, rolling=False):
    def out(*args):
        return subprocess.check_output([*kube, '-n', 'campus-bookstore', *args], text=True).strip()
    with forwarded(kube, 'campus-bookstore', 'storefront', 80) as base:
        product = request(base, '/api/products', {'name': 'Verification Notebook ' + str(time.time_ns()),
                                                'price_cad': '4.50'})
        quote = request(base, f'/api/quotes/{product["id"]}?quantity=2')
        assert quote['total_cad'] == '9.00'
        order = request(base, '/api/orders', {'product_id': product['id'], 'quantity': 2})
        assert order['total_cad'] == '9.00'
        assert request(base, f'/api/orders/{order["order_id"]}') == order
        row = out('exec', 'deployment/orders-db', '--', 'psql', '-U', 'bookstore',
                  '-d', 'bookstore_orders', '-At', '-c',
                  f'SELECT product_id, quantity, unit_price_cents FROM orders WHERE id = {int(order["order_id"])}')
        assert row == f'{product["id"]}|2|450', row
        print('PASS: checkout, saved receipt and PostgreSQL row match')
        if rolling:
            old_pods = json.loads(out('get', 'pods', '-l', 'app=order-service', '-o', 'json'))
            old_uids = {p['metadata']['uid'] for p in old_pods['items']}
            # Observe real customer receipt requests throughout replacement.
            # A successful rollout alone does not prove the gateway stayed usable.
            def rollout():
                out('rollout', 'restart', 'deployment/order-service')
                out('rollout', 'status', 'deployment/order-service', '--timeout=240s')
            samples = verify_continuous_receipt(base, f'/api/orders/{order["order_id"]}', order, rollout)
            print(f'PASS: {samples} receipt requests succeeded throughout rolling restart')
            new_pods = json.loads(out('get', 'pods', '-l', 'app=order-service', '-o', 'json'))
            ready_uids = {p['metadata']['uid'] for p in new_pods['items']
                          if not p['metadata'].get('deletionTimestamp')
                          and any(c['type'] == 'Ready' and c['status'] == 'True'
                                  for c in p.get('status', {}).get('conditions', []))}
            assert ready_uids and ready_uids.isdisjoint(old_uids)
            assert request(base, f'/api/orders/{order["order_id"]}') == order
            print('PASS: rolling restart replaced Order pods; persisted receipt survives')
        return {'order_id': order['order_id'], 'product_id': product['id'],
                'total_cad': order['total_cad'], 'postgres_matched': True,
                'rolling_restart': rolling}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--context', default='docker-desktop',
                        choices=['docker-desktop', 'kind-campus-bookstore-ci', 'campus-bookstore-azure'])
    parser.add_argument('--rolling', action='store_true')
    args = parser.parse_args()
    kube = ['kubectl', '--context', args.context, '--request-timeout=30s']
    checkout(kube, args.rolling)


if __name__ == '__main__':
    main()
