# CI/CD for the Azure deployment

The active workflow is `.github/workflows/ci.yml`. It has three jobs:

| Job | Responsibility |
| --- | --- |
| build-and-test | Unit, integration, end-to-end, browser, observability, deployment and manifest checks |
| kubernetes-deployment | Deploy and verify the base application on a temporary Kind cluster |
| publish-azure | Build/push ACR images and commit desired versions for Argo CD, after both checks pass |

Argo CD performs deployment inside AKS. GitHub Actions uses OIDC and a managed identity with
AcrPush scoped to the registry. It does not need an Azure client secret, a laptop runner or
Kubernetes credentials. Argo CD watches `deploy/azure/app` on master, with HPA replica counts
excluded from reconciliation. The unused deploy-local job was removed.

Follow [AZURE-DEPLOYMENT.md](AZURE-DEPLOYMENT.md) for provisioning, the required GitHub variables,
first image publishing, Argo CD installation, Istio, monitoring and stop/start commands.
Before Azure is configured, publish-azure is skipped intentionally. Once enabled, a successful
image publication means Git was updated; confirm Argo CD is Synced/Healthy and run the live
verification command to prove deployment.

A bot GitOps commit does not recursively start another workflow. An older release does not
overwrite a newer master source commit. Branch protection remains in force; if it prevents
bot writes, use an approved GitOps PR flow rather than weakening protection.
