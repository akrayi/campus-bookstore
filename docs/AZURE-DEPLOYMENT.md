# Deploy Campus Bookstore to Azure with Argo CD and Istio

This is the Azure deployment route. Docker Desktop and a laptop GitHub runner are not required.
Use **Azure Cloud Shell in Bash mode** for the setup commands. The scripts create Azure
resources only when you run them; committing these files does not provision a cluster.

## What will run

| Component | Location and purpose |
| --- | --- |
| AKS | Kubernetes workloads, HPA, Services, RBAC and Cilium NetworkPolicy enforcement |
| Basic ACR | Private storefront, Product and Order images tagged with the tested Git commit |
| GitHub Actions | Tests, builds and pushes images, then commits the desired image versions |
| Argo CD | Watches the Git deployment configuration and applies changes to AKS |
| Managed Istio add-on | External ingress and service-to-service mutual TLS |
| SQLite and PostgreSQL | Separate persistent data stores owned by the two APIs |
| Prometheus, Grafana, Loki and Alloy | Application/cluster metrics, dashboards and centralized logs inside AKS |

```mermaid
flowchart TD
    Source["Application change in GitHub"] --> CI["GitHub Actions tests and image build"]
    CI --> ACR["Azure Container Registry"]
    CI --> Git["Commit desired image versions to Git"]
    Git --> Argo["Argo CD sync"]
    Argo --> AKS["Azure Kubernetes Service"]
    ACR -->|"Pull images"| AKS
```

GitHub Actions does not log into Kubernetes or apply application manifests. Its Azure identity
has **AcrPush on this registry only**, using OIDC rather than a stored Azure client secret.
Argo CD runs inside AKS and performs continuous deployment.

## 1. Open Azure Cloud Shell

Open https://portal.azure.com and launch Cloud Shell. Select **Bash**. Select the intended
Azure for Students subscription before continuing:

```bash
az account list --output table
az account set --subscription "YOUR-STUDENT-SUBSCRIPTION-ID"

git clone https://github.com/akrayi/campus-bookstore.git
cd campus-bookstore
```

The setup requires permission to create resources, managed identities and role assignments
in the selected subscription. Owner normally provides these permissions. Remaining student
credit and regional VM-family quota must be checked; a student subscription is not unlimited.

## 2. Create the Azure infrastructure

```bash
bash scripts/provision_azure.sh
```

Defaults: Canada East, resource group `campus-bookstore-azure-rg`, cluster
`campus-bookstore-aks`, Free cluster-management tier, Basic ACR, and **one Standard_D4s_v3
node (four vCPUs and 16 GB RAM)**. This is a single-node classroom demonstration, with no
node-level high availability. It fits a regional quota of six and DSv3-family quota of four
if no other VMs consume that quota. Production sizing requires additional nodes.

The script checks regional and selected-family quota before creating billable resources.
It supports the four-vCPU D4s_v3, D4s_v5 and D4as_v5 variants and checks the corresponding
family rather than assuming all D-series sizes use the same quota. Azure still checks actual
SKU availability during provisioning. If the region does not offer the selected size or
subscription policy disallows it, select an eligible region before retrying.

Override the defaults only after checking quota and SKU availability:

```bash
LOCATION=eastus NODE_SIZE=Standard_D4s_v3 NODE_COUNT=1 bash scripts/provision_azure.sh
```

The script creates or reuses ACR/AKS, enables the managed Istio add-on and external gateway,
connects AKS to ACR, prepares the database Secret, and configures a user-assigned managed
identity for GitHub OIDC. Existing credentials are reused. An existing orders PVC without
its Secret stops setup rather than generating a replacement password.

It writes **non-secret** environment settings to ignored `output/azure.env` and prints the
GitHub variable values you need. Cloud Shell can be ephemeral. If that file is lost, clone this repository again and run
`bash scripts/connect_azure.sh` to recreate the non-secret settings from existing Azure resources.
No database password, Azure access token or kubeconfig belongs in Git.

```bash
source output/azure.env
kubectl --context "$AKS_CONTEXT" get nodes
kubectl --context "$AKS_CONTEXT" get pods -n aks-istio-system
```

## 3. Set the GitHub repository variables

In GitHub, open this repository > **Settings > Secrets and variables > Actions > Variables**.
Create the following repository variables using the values printed by the script:

| Variable | Value |
| --- | --- |
| `ENABLE_AZURE_DEPLOY` | `true` |
| `AZURE_ACR_NAME` | Printed registry name, without `.azurecr.io` |
| `AZURE_CLIENT_ID` | Printed managed identity client ID |
| `AZURE_TENANT_ID` | Printed Azure tenant ID |
| `AZURE_SUBSCRIPTION_ID` | Printed selected subscription ID |
| `AKS_ISTIO_REVISION` | Actual active revision printed by setup, such as `asm-1-30` |

These IDs are configuration, not passwords. There is **no Azure client-secret variable**.
The managed identity trusts only this repository's `master` branch. Fork pull requests do
not enter the Azure publishing job.

In repository **Settings > Actions > General**, allow workflows to write repository contents
if the repository/organization policy restricts it. The publishing job needs `contents: write`
to commit the desired image versions. If master branch protection requires PRs for every
change, use an approved GitOps PR process or a dedicated GitOps branch; do not disable
branch protection just to bypass a failed push.

## 4. Run CI and publish the first images

Open **Actions > Bookstore CI > Run workflow**, select `master` and run it.

- `build-and-test` runs API, integration, browser and manifest checks.
- `kubernetes-deployment` verifies the base application in an isolated Kind cluster.
- `publish-azure` signs in with OIDC, publishes the three images to ACR and updates
  `deploy/azure/app/application.yaml` with the immutable image tags and real mesh revision.

The committed initial manifest contains **example images**. It is a template until this
first publishing job replaces them. Argo CD bootstrap refuses to deploy those placeholders.
The automatically generated GitOps commit does not recursively trigger another pipeline.
If a newer master commit arrives during an older release, the older release does not
replace its desired state.

## 5. Install Argo CD and start deployment

After the Azure publishing job passes, return to Cloud Shell:

```bash
git pull --ff-only
source output/azure.env
bash scripts/bootstrap_argocd_azure.sh
```

The script installs pinned Argo CD `v3.6.6` and creates its AppProject and Application.
The project permits this repository and the bookstore namespace. Argo CD then creates the
application, persistent storage, HPA, security policies and Istio routing.

```bash
kubectl --context "$AKS_CONTEXT" -n argocd get application campus-bookstore -w
```

Wait for **Synced** and **Healthy**, then press Ctrl+C to stop watching.

Argo CD uses self-heal, while automatic pruning is disabled to protect persistent resources
from an accidental Git deletion. The HPA owns Order Service replica counts; Argo CD ignores
that field. It also ignores the Order Service rolling-restart annotation used by verification.

## 6. Install monitoring and logging

```bash
bash scripts/setup_monitoring_azure.sh
```

This installs the in-cluster Prometheus/Grafana stack, persistent Loki storage, Alloy log
collection, the API ServiceMonitor, Envoy PodMonitor and bookstore dashboard. Prometheus
and Grafana also have PVCs in the Azure configuration. The control-plane endpoints that
AKS does not expose are disabled. No separate Azure Managed Grafana or Log Analytics
workspace is provisioned by these scripts.

## 7. Open the public application

```bash
kubectl --context "$AKS_CONTEXT" -n aks-istio-ingress get service aks-istio-ingressgateway-external
```

Open `http://EXTERNAL-IP` using the address in that output. Istio sends incoming requests
to nginx, which serves the website and proxies API requests. Public access uses HTTP for
this coursework demonstration; a production deployment needs a domain, TLS and application
access controls. No payment or authentication data is collected by this demo.

Add example products through the public API:

```bash
export DEMO_PRODUCT_URL="http://EXTERNAL-IP/api"
python3 scripts/seed_demo.py
unset DEMO_PRODUCT_URL
```

For Argo CD, Grafana and Prometheus, use private port-forwards and Cloud Shell Web Preview.
Run one foreground tunnel at a time, or use separate Cloud Shell sessions.

```bash
# Grafana: choose Web Preview port 8080.
kubectl --context "$AKS_CONTEXT" -n monitoring port-forward --address 0.0.0.0 svc/bookstore-monitoring-grafana 8080:80
```

Grafana username is `admin`. Obtain its generated password privately in another session:

```bash
kubectl --context "$AKS_CONTEXT" -n monitoring get secret bookstore-monitoring-grafana -o jsonpath='{.data.admin-password}' | base64 --decode
```

For Argo CD, open another Cloud Shell session, return to the repository, source
`output/azure.env`, and run:

```bash
kubectl --context "$AKS_CONTEXT" -n argocd port-forward --address 0.0.0.0 svc/argocd-server 8080:80
```

Choose Cloud Shell **Web Preview > Preview on port 8080**. The bootstrap configures Argo CD
for HTTP behind this authenticated HTTPS preview proxy; its Service stays ClusterIP-only,
with no public load balancer. Do not expose that HTTP service directly to the internet.
The username is `admin`. Retrieve its initial password privately in another session:

```bash
kubectl --context "$AKS_CONTEXT" -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 --decode
```

## 8. Verify the complete deployed system

In Cloud Shell, Python verification uses the standard library; no Flask installation is
needed on the host for these live checks:

```bash
python3 scripts/verify_demo.py --context campus-bookstore-azure --rolling --scaling
```

This creates one clearly named verification product and order, checks the PostgreSQL row,
verifies permitted and blocked network paths using real protocol responses, checks RBAC,
confirms API metrics and recent Loki logs, observes Istio mutual TLS telemetry, checks Argo CD
Synced/Healthy status, performs an Order Service rolling restart while continuously checking receipt availability,
and observes actual HPA scale-up. The Order pod drains for ten seconds before Gunicorn
receives its shutdown signal, allowing endpoint/network updates to propagate. Results and image versions go to ignored `output/verification.json`.

To demonstrate CD, change the storefront text or another application feature, commit and
push to master. Show successful CI, new ACR image tags, the automated GitOps commit, and
Argo CD reconciling the cluster. CI success alone is not proof of Argo CD deployment.

## 9. Stop overnight and restart before the demo

```bash
bash scripts/azure_power.sh stop
bash scripts/azure_power.sh status
```

Stopping the cluster saves node compute charges. ACR, disks, public IP and applicable other
resources continue to incur charges. Turning off the laptop does not stop Azure.

If Cloud Shell has reset, clone this repository again and select the same subscription.
The power helper can use the default resource-group/cluster names without the old file.
Start at least an hour before the demonstration, leaving time to check recovery:

```bash
bash scripts/azure_power.sh start
bash scripts/connect_azure.sh
source output/azure.env
python3 scripts/verify_demo.py --context campus-bookstore-azure --rolling --scaling
```

Azure advises waiting 15–30 minutes after stopping before requesting a restart. A restart
can also be delayed by regional capacity. Existing PVCs and configuration are retained by
normal stop/start. After the project is no longer needed, review the dedicated resource
group and retained disks for deliberate cleanup; these scripts never delete them automatically.

## Mesh behavior and storage tradeoffs

The namespace uses the actual revision of the managed Istio add-on. PostgreSQL explicitly
opts out of sidecar injection. DestinationRules force mutual TLS for meshed API clients.
PeerAuthentication is PERMISSIVE so Prometheus outside the mesh can scrape application
metrics; NetworkPolicies restrict those monitoring connections. Do not describe this as
namespace-wide STRICT mTLS. The verifier checks that actual service requests used mTLS.

Product Service remains a single SQLite replica using Recreate. Order Service scales with
HPA and uses rolling updates. Separate PVCs preserve the product catalog and orders.
The custom application StorageClass uses Standard SSD LRS and Retain. Retained disks
continue to cost money until you deliberately remove them.
