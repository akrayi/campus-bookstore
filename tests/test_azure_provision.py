"""Provisioning must stop before creating resources when student quota is insufficient."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipIf(os.name == 'nt', 'Cloud Shell provisioning uses Bash')
class AzureProvisionTests(unittest.TestCase):
    def test_insufficient_quota_stops_before_billable_resources(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            fake = folder/'az'
            fake.write_text('''#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$BOOKSTORE_AZ_TEST_LOG"
case "$*" in
  *"account show --query id"*) echo 11111111-1111-1111-1111-111111111111 ;;
  *"account show --query tenantId"*) echo 22222222-2222-2222-2222-222222222222 ;;
  *"vm list-usage"*) echo '[{"name":{"value":"cores","localizedValue":"Total Regional vCPUs"},"limit":4,"currentValue":0}]' ;;
  *) echo 'Unexpected Azure call' >&2; exit 90 ;;
esac
''')
            fake.chmod(0o755)
            for name in ('kubectl','helm'):
                p=folder/name;p.write_text('#!/bin/sh\nexit 0\n');p.chmod(0o755)
            log=folder/'calls.log'
            env={**os.environ,'PATH':str(folder)+os.pathsep+os.environ['PATH'],
                 'BOOKSTORE_AZ_TEST_LOG':str(log),'NODE_COUNT':'2','NODE_SIZE':'Standard_D4as_v5'}
            result=subprocess.run(['bash','scripts/provision_azure.sh'],cwd=ROOT,env=env,text=True,capture_output=True,timeout=10)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('quota',result.stderr+result.stdout)
            calls=log.read_text()
            self.assertNotIn('group create',calls)
            self.assertNotIn('aks create',calls)
            self.assertNotIn('acr create',calls)

