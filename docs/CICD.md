# Automated build, test and deployment

Every push and pull request to master runs the complete pipeline in `.github/workflows/ci.yml`.

1. **build-and-test** installs locked dependencies, validates manifests, runs both API unit suites,
   builds Docker images, starts isolated Compose services, and runs integration, end-to-end,
   deployment-watcher regression and Playwright browser tests.
2. **kubernetes-deployment** runs only after tests pass. It creates a disposable **local Kind cluster
   inside the GitHub runner**, builds commit-tagged images, loads them into Kind, applies the
   application's real Kubernetes manifests, and waits for all deployments. It installs the
   NetworkPolicy controller, metrics-server, Prometheus, Grafana, Loki and Alloy. It verifies
   real checkout and PostgreSQL persistence, allowed/denied network paths, RBAC, live API
   metrics and centralized logs, a rolling restart, and actual HPA scale-up. Its JSON verification
   report is downloadable as the `kubernetes-verification` Actions artifact.
3. **deploy-local**, when explicitly configured, deploys the same tested commit to the student's
   Docker Desktop cluster through a self-hosted Windows runner. It runs only for master push
   or manual events, never pull requests. It depends on both preceding jobs.

Kind in GitHub proves deployment automation on a real local Kubernetes cluster. It does not
connect to the student's laptop. Use one of the following options to deploy the laptop too.

## Laptop deployment without registering a runner

Start Docker Desktop Kubernetes. From the repository root in VS Code Command Prompt:

```cmd
python scripts/init_env.py
python scripts/setup_cluster.py
python deploy_local.py --once
python scripts/setup_monitoring.py
python scripts/verify_demo.py --rolling --scaling
scripts\start_demo.cmd
```

`--once` deploys the latest successful master push commit and exits. Without `--once`, the
watcher polls every two minutes and automatically deploys new successful master pushes.
It checks out the **exact tested SHA**, builds all application images with that SHA,
preserves database volumes and existing credentials, waits for rollouts, verifies infrastructure,
and tests checkout and rolling restart before writing `output/deployment.json`.
The local ignored `.env` is used for a first deployment; its password is never written to evidence.
A failed rollout or verification does not record a successful deployment. If public GitHub API
rate limits are reached, optionally provide `GH_TOKEN` locally; never commit or display it.

## Direct GitHub Actions deployment to the laptop

In repository Settings > Actions > Runners, register a Windows x64 self-hosted runner on the
laptop with label `campus-bookstore`. Follow GitHub's generated registration instructions.
The account needs Docker Desktop Linux containers, kubectl, Git and the Docker Desktop
kubeconfig. The workflow installs Python, Node and Helm, checks engine/node readiness,
prepares policy enforcement/resource metrics, deploys the application, and reconciles
monitoring/logging. It then verifies checkout, security, metrics, logs, rolling restart
and HPA scale-up. Keep the runner online.

Add the repository Actions variable `ENABLE_LOCAL_DEPLOY=true`. Optionally provide the
Actions secret `BOOKSTORE_POSTGRES_PASSWORD` when supplying known initial credentials;
an existing database Secret is always reused.
For a brand-new database with no existing orders PVC, the deployer can generate a private
password automatically. If a database volume exists without its Secret, restore its original
password; deployment deliberately stops rather than guessing or replacing credentials.
Push to master and show all three jobs succeeding for the same SHA. Only one laptop deployment
method should run at a time. A skipped optional laptop job is not evidence of a laptop deployment.

## Inspect deployed versions

```cmd
kubectl --context docker-desktop get deployments -n campus-bookstore -o wide
kubectl --context docker-desktop get deployment storefront -n campus-bookstore -o jsonpath="{.metadata.annotations.bookstore/source-tag}"
type output\deployment.json
```

Compare the full image tags with the successful Actions commit. The JSON report reflects
its recorded deployment time; rerun verification after changing or restarting infrastructure.
