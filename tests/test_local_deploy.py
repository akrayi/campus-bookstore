"""Local deployment failures must be bounded and existing credentials preserved."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('local_deploy', Path(__file__).resolve().parents[1] / 'scripts/deploy.py')
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)
KUBE = ['kubectl', '--context', 'docker-desktop']


class LocalDeploymentTests(unittest.TestCase):
    def test_hung_docker_fails_with_actionable_timeout(self):
        with patch.object(deploy.subprocess, 'run', side_effect=subprocess.TimeoutExpired('docker', 30)) as run:
            with self.assertRaisesRegex(RuntimeError, 'did not respond within 30s'):
                deploy.run('docker', 'info', capture=True, timeout=30)
            self.assertEqual(run.call_args.kwargs['timeout'], 30)

    def test_captured_kubernetes_error_is_visible(self):
        result = subprocess.CompletedProcess([], 1, '', 'connection refused')
        with patch.object(deploy.subprocess, 'run', return_value=result):
            with self.assertRaisesRegex(RuntimeError, 'connection refused'):
                deploy.run(*KUBE, 'get', 'nodes', capture=True)

    def test_secret_input_validation_does_not_leak_secret(self):
        result = subprocess.CompletedProcess([], 1, '', 'secret-body-must-not-be-shown')
        with patch.object(deploy.subprocess, 'run', return_value=result) as run:
            with self.assertRaises(RuntimeError) as error:
                deploy.run(*KUBE, 'apply', '-f', '-', stdin='private-password')
            self.assertEqual(run.call_args.kwargs['stderr'], subprocess.PIPE)
            self.assertNotIn('private-password', str(error.exception))
            self.assertNotIn('secret-body', str(error.exception))

    def test_existing_database_secret_is_never_replaced(self):
        with patch.object(deploy, 'run', return_value=json.dumps({'data': {'POSTGRES_PASSWORD': 'existing'}})) as run:
            deploy.ensure_database_secret(KUBE)
            self.assertEqual(run.call_count, 1)

    def test_password_is_generated_only_for_new_empty_database(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ):
            os.environ.pop('POSTGRES_PASSWORD', None)
            with patch.object(deploy, 'ROOT', Path(directory)), patch.object(deploy, 'run', side_effect=['', '', None]) as run:
                deploy.ensure_database_secret(KUBE)
                secret = json.loads(run.call_args.kwargs['stdin'])
                self.assertEqual(len(secret['stringData']['POSTGRES_PASSWORD']), 64)
                self.assertEqual(secret['metadata']['name'], 'orders-db-secret')

    def test_existing_volume_without_password_stops_safely(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ):
            os.environ.pop('POSTGRES_PASSWORD', None)
            with patch.object(deploy, 'ROOT', Path(directory)), \
                 patch.object(deploy, 'run', side_effect=['', 'persistentvolumeclaim/orders-db-data']) as run:
                with self.assertRaisesRegex(RuntimeError, 'Restore its original'):
                    deploy.ensure_database_secret(KUBE)
                self.assertEqual(run.call_count, 2)

    def test_not_ready_node_stops_before_build(self):
        node = {'items': [{'metadata': {'name': 'docker-desktop'},
                           'status': {'conditions': [{'type': 'Ready', 'status': 'False'}]}}]}
        with patch.object(deploy, 'run', side_effect=['Docker Desktop', json.dumps(node)]):
            with self.assertRaisesRegex(RuntimeError, 'not Ready'):
                deploy.preflight(KUBE)
