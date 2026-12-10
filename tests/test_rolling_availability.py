"""Rolling verification must fail if users see even one gateway error."""
import importlib.util
from pathlib import Path
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

spec = importlib.util.spec_from_file_location('rolling_smoke',Path(__file__).resolve().parents[1]/'scripts/kubernetes_smoke.py')
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)


class RollingAvailabilityTests(unittest.TestCase):
    def test_gateway_error_during_rollout_fails_verification(self):
        rolling = threading.Event()
        observed = threading.Event()
        expected = {'order_id': 7}
        def request(*args):
            if rolling.is_set():
                observed.set()
                raise HTTPError('http://storefront/api/orders/7',502,'Bad Gateway',{},None)
            return expected
        def rollout():
            rolling.set()
            self.assertTrue(observed.wait(2),'No request observed during rollout')
        with patch.object(smoke,'request',side_effect=request):
            with self.assertRaisesRegex(RuntimeError,'502'):
                smoke.verify_continuous_receipt('http://storefront','/api/orders/7',expected,rollout,interval=0.001)

    def test_healthy_receipts_remain_verified_during_rollout(self):
        rolling = threading.Event()
        observed = threading.Event()
        expected = {'order_id': 7, 'total_cad': '9.00'}
        def request(*args):
            if rolling.is_set():
                observed.set()
            return expected
        def rollout():
            rolling.set()
            self.assertTrue(observed.wait(2),'No request observed during rollout')
        with patch.object(smoke,'request',side_effect=request):
            samples=smoke.verify_continuous_receipt('http://storefront','/api/orders/7',expected,rollout,interval=0.001)
        self.assertGreaterEqual(samples,2)
