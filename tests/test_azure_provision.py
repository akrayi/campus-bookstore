"""Student quota validation must happen before billable Azure resources are created."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]


@unittest.skipIf(os.name=='nt','Azure Cloud Shell provisioning uses Bash')
class AzureProvisionTests(unittest.TestCase):
    def run_case(self,total,family,nodes=1):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            fake=folder/'az'
            fake.write_text('''#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$BOOKSTORE_AZ_TEST_LOG"
case "$*" in
  *"account show --query id"*) echo 11111111-1111-1111-1111-111111111111 ;;
  *"account show --query tenantId"*) echo 22222222-2222-2222-2222-222222222222 ;;
  *"vm list-usage"*) printf '%s\\n' "$BOOKSTORE_TEST_QUOTA" ;;
  *"provider register"*) echo 'Test stops after quota validation, before provisioning' >&2; exit 91 ;;
  *) echo 'Unexpected Azure call' >&2; exit 92 ;;
esac
''')
            fake.chmod(0o755)
            for name in ('kubectl','helm'):
                p=folder/name;p.write_text('#!/bin/sh\nexit 0\n');p.chmod(0o755)
            rows=[{'name':{'value':'cores','localizedValue':'Total Regional vCPUs'},'limit':total,'currentValue':'0' if isinstance(total,str) else 0},
                  {'name':{'value':'standardDSv3Family','localizedValue':'Standard DSv3 Family vCPUs'},'limit':family,'currentValue':'0' if isinstance(family,str) else 0}]
            log=folder/'calls.log'
            env={**os.environ,'PATH':str(folder)+os.pathsep+os.environ['PATH'],
                 'BOOKSTORE_AZ_TEST_LOG':str(log),'BOOKSTORE_TEST_QUOTA':json.dumps(rows),
                 'NODE_COUNT':str(nodes),'NODE_SIZE':'Standard_D4s_v3'}
            result=subprocess.run(['bash','scripts/provision_azure.sh'],cwd=ROOT,env=env,text=True,capture_output=True,timeout=10)
            calls=log.read_text()
            self.assertNotIn('group create',calls)
            self.assertNotIn('aks create',calls)
            self.assertNotIn('acr create',calls)
            return result,calls

    def test_six_regional_and_four_family_cores_accept_one_demo_node(self):
        result,calls=self.run_case(6,4)
        self.assertEqual(result.returncode,91,result.stderr)
        self.assertIn('provider register',calls)

    def test_string_quota_values_from_cloud_shell_are_accepted(self):
        result,calls=self.run_case('6','4')
        self.assertEqual(result.returncode,91,result.stderr)
        self.assertIn('provider register',calls)

    def test_insufficient_regional_quota_stops_before_provisioning(self):
        result,calls=self.run_case(6,8,nodes=2)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Not enough Total Regional',result.stderr)
        self.assertNotIn('provider register',calls)

    def test_insufficient_selected_family_quota_stops_before_provisioning(self):
        result,calls=self.run_case(6,0)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Not enough Standard DSv3',result.stderr)
        self.assertNotIn('provider register',calls)
