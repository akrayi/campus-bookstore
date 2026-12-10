"""Deployment must use the tested SHA and record success only after verification."""
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('bookstore_deployer', Path(__file__).resolve().parents[1] / 'deploy_local.py')
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)
SHA = 'a' * 40
RUN = {'conclusion': 'success', 'head_sha': SHA, 'html_url': 'https://github.com/akrayi/campus-bookstore/actions/runs/1'}


def response(run):
    return io.BytesIO(json.dumps({'workflow_runs': [run]}).encode())


class DeploymentTests(unittest.TestCase):
    def test_incomplete_ci_never_deploys(self):
        with patch.object(deploy, 'urlopen', return_value=response({**RUN, 'conclusion': None})), \
             patch.object(deploy, 'run') as run:
            self.assertIsNone(deploy.check_and_deploy(None))
            run.assert_not_called()

    def test_already_deployed_commit_is_not_rebuilt(self):
        with patch.object(deploy, 'urlopen', return_value=response(RUN)), patch.object(deploy, 'run') as run:
            self.assertEqual(deploy.check_and_deploy(SHA), SHA)
            run.assert_not_called()

    def test_exact_commit_is_verified_before_evidence_is_saved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '.env').write_text('POSTGRES_PASSWORD=local-test-password\n')
            def execute(*args, **kwargs):
                if str(args[1]).endswith('deploy.py'):
                    self.assertEqual(os.environ['POSTGRES_PASSWORD'], 'local-test-password')
                    self.assertFalse((root / 'output/deployment.json').exists())
            with patch.dict(os.environ), patch.object(deploy, 'ROOT', root), \
                 patch.object(deploy, 'STATE', root / 'output/deployment.json'), \
                 patch.object(deploy, 'urlopen', return_value=response(RUN)), \
                 patch.object(deploy, 'run', side_effect=execute) as run, \
                 patch.object(deploy.subprocess, 'check_output', return_value=SHA + '\n'):
                os.environ.pop('POSTGRES_PASSWORD', None)
                self.assertEqual(deploy.check_and_deploy(None), SHA)
                self.assertNotIn('POSTGRES_PASSWORD', os.environ)
                commands = [call.args for call in run.call_args_list]
                self.assertTrue(any('checkout' in c and '--detach' in c and SHA in c for c in commands))
                self.assertTrue(any(str(c[1]).endswith('verify_cluster.py') for c in commands))
                self.assertTrue(any(str(c[1]).endswith('kubernetes_smoke.py') for c in commands))
                evidence = (root / 'output/deployment.json').read_text()
                self.assertEqual(json.loads(evidence)['commit'], SHA)
                self.assertNotIn('local-test-password', evidence)

    def test_failed_deployment_never_records_success(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'output/deployment.json'
            def execute(*args, **kwargs):
                if str(args[1]).endswith('deploy.py'):
                    raise subprocess.CalledProcessError(1, ['python', 'deploy.py'])
            with patch.object(deploy, 'STATE', state), \
                 patch.object(deploy, 'urlopen', return_value=response(RUN)), \
                 patch.object(deploy, 'run', side_effect=execute), \
                 patch.object(deploy.subprocess, 'check_output', return_value=SHA):
                with self.assertRaises(subprocess.CalledProcessError):
                    deploy.check_and_deploy(None)
                self.assertFalse(state.exists())
