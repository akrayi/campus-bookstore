"""Deploy an exact successful master push commit to Docker Desktop Kubernetes."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
REPO_URL = 'https://github.com/akrayi/campus-bookstore.git'
RUNS_URL = ('https://api.github.com/repos/akrayi/campus-bookstore/'
            'actions/workflows/ci.yml/runs?branch=master&event=push&per_page=1')
POLL_SECONDS = 120
STATE = ROOT / 'output/deployment.json'


def run(*args, cwd=None):
    subprocess.run(args, cwd=cwd, check=True)


def check_and_deploy(last_deployed):
    headers = {'Accept': 'application/vnd.github+json', 'User-Agent': 'campus-bookstore-cd'}
    if os.getenv('GH_TOKEN'):
        headers['Authorization'] = 'Bearer ' + os.environ['GH_TOKEN']
    with urlopen(Request(RUNS_URL, headers=headers), timeout=20) as response:
        runs = json.load(response)['workflow_runs']
    if not runs or runs[0]['conclusion'] != 'success':
        print('Waiting for the latest master CI run to pass.', flush=True)
        return last_deployed
    latest = runs[0]
    sha = latest['head_sha']
    if sha == last_deployed:
        print(f'Already deployed {sha[:7]}. Waiting for a new commit.', flush=True)
        return last_deployed
    with tempfile.TemporaryDirectory() as temp:
        source = Path(temp) / 'source'
        run('git', 'clone', '--quiet', '--no-checkout', REPO_URL, str(source))
        run('git', '-C', str(source), 'checkout', '--quiet', '--detach', sha)
        actual = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
        if actual != sha:
            raise RuntimeError('Checked-out commit does not match successful CI.')
        # The temporary checkout has no .env. Forward the existing local password
        # through the process environment only; never print it or write it to evidence.
        previous = os.environ.get('POSTGRES_PASSWORD')
        if not previous and (ROOT / '.env').exists():
            for line in (ROOT / '.env').read_text(encoding='utf-8-sig').splitlines():
                if line.startswith('POSTGRES_PASSWORD='):
                    os.environ['POSTGRES_PASSWORD'] = line.partition('=')[2].strip().strip('\"\'')
                    break
        try:
            print(f'Deploying tested commit {sha}', flush=True)
            run(sys.executable, str(source / 'scripts/deploy.py'), '--tag', sha, cwd=source)
            run(sys.executable, str(source / 'scripts/verify_cluster.py'), cwd=source)
            run(sys.executable, str(source / 'scripts/kubernetes_smoke.py'), '--rolling', cwd=source)
        finally:
            if previous is None:
                os.environ.pop('POSTGRES_PASSWORD', None)
            else:
                os.environ['POSTGRES_PASSWORD'] = previous
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps({'status': 'passed', 'commit': sha, 'ci_run': latest['html_url'],
        'context': 'docker-desktop', 'deployed_at': datetime.now(timezone.utc).isoformat(),
        'checkout_and_rolling_restart_verified': True}, indent=2) + '\n', encoding='utf-8')
    print(f'PASS: deployed and verified {sha}. Evidence: {STATE}', flush=True)
    return sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once', action='store_true', help='Deploy once and exit; fail if CI is not ready.')
    args = parser.parse_args()
    last_deployed = None
    while True:
        try:
            last_deployed = check_and_deploy(last_deployed)
            if args.once:
                if last_deployed is None:
                    raise RuntimeError('No successful latest CI run is ready to deploy.')
                return
        except (OSError, subprocess.CalledProcessError, ValueError, KeyError, RuntimeError) as error:
            if args.once:
                raise
            print(f'Deployment check failed: {error}. Retrying in two minutes.', flush=True)
        time.sleep(POLL_SECONDS)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nDeployment watcher stopped.')
