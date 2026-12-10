# Campus Bookstore

**Azure deployment:** follow [the Azure run guide](docs/AZURE-DEPLOYMENT.md).
The delivery path is **GitHub Actions → ACR → Git configuration → Argo CD → AKS**,
with Istio ingress and service-to-service mutual TLS. The unused laptop deployment
job has been removed; Docker Desktop is optional for local development.


Campus Bookstore is a small online store built to show how a microservices application works from development through deployment. A customer can browse products, choose a quantity, check the price in Canadian dollars, place an order, and look up the saved receipt later.

The project brings together two Python services, separate databases, a web interface, Docker, Kubernetes, automated testing, CI/CD, monitoring, and centralized logging. Everything can run locally. The application demonstrates ordering; it does not collect payments.

## How the application is organized

The application has two business services. Each service owns its data and communicates through an API.

| Component | Responsibility | Technology and storage |
| --- | --- | --- |
| Storefront and API gateway | Displays the shop and forwards browser requests to the appropriate API | HTML, CSS, JavaScript and nginx |
| Product Service | Creates products and provides the catalog, names and prices | Flask, Gunicorn and its own SQLite database |
| Order Service | Calculates quotes, creates orders and retrieves saved receipts | Flask and Gunicorn; its own PostgreSQL database |
| PostgreSQL | Stores the orders owned by Order Service | PostgreSQL 17 |

Product Service and Order Service have **separate databases**. Order Service does not open the product database. When it needs a product's current name or price, it asks Product Service over HTTP. This keeps the responsibilities clear and lets each service manage its own data.

```mermaid
flowchart TD
    Browser["Customer's browser"] --> Gateway["nginx storefront and gateway"]
    Gateway -->|"Products API"| Products["Product Service"]
    Gateway -->|"Quotes and orders API"| Orders["Order Service"]
    Orders -->|"HTTP: request product details"| Products
    Products --> Catalog[("SQLite: product catalog")]
    Orders --> Database[("PostgreSQL: saved orders")]
```

In Kubernetes, the services find each other using names such as `product-service` and `orders-db`. Kubernetes DNS resolves those names, so the application does not need to know individual pod IP addresses.

See [the detailed architecture](docs/ARCHITECTURE.md) for service boundaries, security and deployment tradeoffs.

## What happens when someone places an order?

For example, suppose a notebook costs **CAD 4.50** and the customer chooses **2**.

1. The browser asks Order Service for a quote through nginx. Order Service fetches the current notebook price from Product Service and calculates **CAD 9.00**.
2. When the customer clicks **Place order**, the browser sends the product ID and quantity. The server fetches the price again; it does not trust a total supplied by the browser.
3. Order Service saves the product ID, product name, quantity, currency and unit price in PostgreSQL. PostgreSQL generates an order number.
4. The API returns the saved order number. The browser then retrieves that order from the receipt endpoint and displays it.
5. The customer can copy the order number, print the receipt, or use **Find receipt** later.

```mermaid
sequenceDiagram
    actor Customer
    participant UI as Browser and nginx
    participant Orders as Order Service
    participant Products as Product Service
    participant DB as PostgreSQL
    Customer->>UI: Place an order
    UI->>Orders: Product ID and quantity
    Orders->>Products: Request current product details
    Products-->>Orders: Name and CAD price
    Orders->>DB: Save the order
    DB-->>Orders: Generated order number
    Orders-->>UI: Saved order number
    UI->>Orders: Retrieve the receipt
    Orders->>DB: Read the saved order
    DB-->>Orders: Saved order details
    Orders-->>UI: Receipt
    UI-->>Customer: Show confirmation and receipt
```

Money is stored as **integer cents**, which avoids floating-point rounding when saving prices. The order keeps a snapshot of the name and price at purchase time. Retrieving a receipt reads the saved order rather than recalculating it from today's catalog.

Each order contains one product and its quantity. There is no multi-product cart, payment collection, tax or shipping calculation. **Manage products** is an unauthenticated demonstration page for adding products; editing and deletion are not implemented.

## Docker and Kubernetes serve different purposes

Docker packages the APIs and storefront into images. Docker Compose starts the application on a developer's machine with its dependencies. Kubernetes runs those components as managed workloads and adds service discovery, probes, scaling, security policies and rolling updates.

| Environment | Website | Data and purpose |
| --- | --- | --- |
| Docker Compose | http://localhost:3000 | Independent local application with Compose volumes |
| Docker Desktop Kubernetes | http://localhost:3002 after port-forwarding | Full local demonstration with Kubernetes storage and monitoring |
| Isolated Compose tests | http://localhost:3100 | Separate test network, ports and volumes |
| Kind in GitHub Actions | Temporary runner-local cluster | Automated Kubernetes deployment and verification |
| Azure AKS | Public IP through Istio ingress | Azure disks, Argo CD delivery, monitoring and logging |

**Use the Kubernetes website on port 3002 when demonstrating monitoring.** The Compose application has separate data; its traffic is not collected by this Kubernetes monitoring setup.

The API images use Python slim and the storefront uses nginx Alpine. Application containers run without root. Docker health checks wait for dependencies, and persistent volumes keep products and receipts across normal restarts.

## Run with Docker Compose

You need Docker Desktop running Linux containers and Python for the setup helper. Run commands from the repository root. Windows examples use VS Code's **Command Prompt** terminal.

```cmd
python scripts/init_env.py
docker compose up --build -d --wait
```

The helper creates a random database password in the ignored `.env` file only when that file does not already exist. Keep the password associated with existing database volumes.

Open http://localhost:3000. To add six example catalog items:

```cmd
python scripts/seed_demo.py
```

The seed helper uses the Product API. Sequential reruns skip matching names and preserve existing products, prices and orders. Run one seed process at a time.

## Run the complete application in Kubernetes

Install Docker Desktop with Kubernetes enabled, Python, Git, Node.js/npm, kubectl and Helm. This laptop deployment is designed for the single-node **docker-desktop** cluster. It does not target a cloud cluster.

For the first setup:

```cmd
kubectl config current-context
python scripts/init_env.py
python scripts/setup_cluster.py
python scripts/deploy.py
python scripts/setup_monitoring.py
python scripts/verify_demo.py --rolling --scaling
scripts\start_demo.cmd
```

The context should be `docker-desktop`. The setup installs a NetworkPolicy controller and resource metrics. Deployment builds the application images, creates or reuses the database Secret, validates the manifests against the API server, and waits for all four deployments. Existing database credentials and PVCs are preserved. A new empty orders database can receive a generated private password; existing volumes without credentials require the original password.

The verification command creates one clearly named verification product and order, checks the saved PostgreSQL row, tests network restrictions and RBAC, verifies metrics and logs, performs an Order Service rolling restart, and observes HPA scaling. It saves its actual results in `output/verification.json`. Allow several minutes for monitoring and scaling.

| Address | What you will see |
| --- | --- |
| http://localhost:3002 | Kubernetes bookstore |
| http://localhost:3001/d/campus-bookstore | Campus Bookstore Grafana dashboard |
| http://localhost:9090 | Prometheus queries and target health |

Keep the three port-forward windows open. See [the complete Windows run guide](docs/DEMO-CMD.md) for seeding the Kubernetes catalog, signing into Grafana, troubleshooting and shutdown.

## Kubernetes behavior and security

| Feature | How this project uses it |
| --- | --- |
| Deployments and ClusterIP Services | Run the storefront, APIs and PostgreSQL; provide stable internal addresses |
| ConfigMaps and Secrets | Separate ordinary configuration from database credentials |
| PersistentVolumeClaims | Preserve the SQLite catalog and PostgreSQL orders |
| Health and readiness probes | Distinguish a running API process from one that can access its database |
| Horizontal Pod Autoscaler | Scales Order Service from one to three replicas using CPU utilization |
| Rolling updates | Replaces Order Service pods with `maxUnavailable: 0` and `maxSurge: 1` |
| RBAC | A reader ServiceAccount can list pods but cannot delete them |
| NetworkPolicies | Allow required API/database connections and block unwanted paths |
| Container security | Application containers run without root, drop capabilities and disable privilege escalation |
| Gateway rate limiting | nginx limits API requests and returns 429 when its allowance is exceeded |

NetworkPolicies require enforcement. `setup_cluster.py` installs kube-router in firewall-only mode for Docker Desktop. `verify_cluster.py` checks both allowed and denied connections.

Order Service is stateless and can have multiple replicas. Product Service uses a single SQLite database on a PVC, so it deliberately stays at one replica and uses **Recreate**. PostgreSQL also uses Recreate. Demonstrate rolling updates with **Order Service**; the SQLite service is not a zero-downtime deployment.

## CI/CD: from a commit to a running application

The GitHub Actions workflow runs on pushes and pull requests to `master`.

1. **Build and test:** validate manifests, run unit tests, build Docker images, start isolated
   Compose services, and run integration, end-to-end and browser tests.
2. **Kubernetes verification:** deploy the base application into a temporary Kind cluster on
   GitHub's runner. Check checkout, storage, security, monitoring, rolling restart and HPA.
3. **Publish for Azure:** once Azure is configured, use GitHub OIDC to sign in with a managed
   identity. Build and push immutable images to ACR, then commit their versions and the actual
   Istio revision into `deploy/azure/app/application.yaml`.
4. **Argo CD deployment:** Argo CD notices the desired configuration changed in Git and updates
   the running application in AKS. Show **Synced** and **Healthy** as the deployment result.

The GitHub publishing identity can push to the specific registry; it does not receive cluster
administrator access. Argo CD runs inside the cluster. No laptop runner or stored Azure client
secret is needed for this Azure route. The publishing job is enabled after you create the Azure
resources and configure the repository variables in [the Azure guide](docs/AZURE-DEPLOYMENT.md).

The initial Azure manifest has placeholder images. The first publishing run replaces them;
the Argo CD bootstrap script refuses to activate those placeholders. Configuration being
present in Git is not evidence that Azure has already been provisioned or tested.

Local helper scripts remain available for optional local development, but automatic laptop
deployment is no longer part of the workflow.

## Monitoring and centralized logs

Prometheus scrapes each API's `/metrics` endpoint. Grafana displays request rate, response-time percentiles, server errors, pod CPU and memory, and desired Order Service replicas. Alloy collects application pod logs and sends them to Loki, which Grafana queries.

Browse the Kubernetes store and place an order, then allow time for scraping. In Grafana Explore, select Loki and query:

```logql
{namespace="campus-bookstore"}
```

In Prometheus, a useful request-rate query is:

```promql
sum by (service) (rate(bookstore_http_requests_total[2m]))
```

Monitoring configuration and access instructions are in [monitoring/README.md](monitoring/README.md). Loki has persistent storage. Prometheus and Grafana runtime storage is ephemeral in this local setup; their configuration and dashboard can be recreated from the repository. Alert notifications are disabled.

## Tests and reliability

Tests cover valid purchases, invalid input, unavailable dependencies, malformed product responses, saved receipts and database contents. Browser tests also check repeated clicks, backend outage feedback, receipt actions and mobile/desktop widths.

Tests run against a separate Compose project so they do not write to the demonstration catalog or order database.

```cmd
docker compose -p campus-bookstore-tests -f compose.yaml -f compose.test.yaml up --build -d --wait
python -m pip install -r product-service/requirements.txt -r order-service/requirements.txt
python -m unittest discover -s product-service -p test_app.py -v
python -m unittest discover -s order-service -p test_orders.py -v
python -m unittest discover -s tests -p "test_*.py" -v
npm.cmd ci --prefix tests
npm.cmd exec --prefix tests -- playwright install chromium
npm.cmd run --prefix tests manifests
npm.cmd run --prefix tests browser
```

Run browser tests after the Python tests. The browser suite temporarily stops and restores only the isolated test Order Service to check outage handling.

The client blocks repeated clicks while saving. If a response is interrupted, it warns that the order may already have been saved. This is useful feedback, but the API does not implement server-side idempotency.

## API reference

Browser requests use the nginx `/api` prefix. Internal service endpoints omit that prefix.

| Service | Method and endpoint | Purpose |
| --- | --- | --- |
| Product | `POST /products` | Create a product with a name and CAD price |
| Product | `GET /products` | List the catalog |
| Product | `GET /products/{id}` | Retrieve one product |
| Order | `GET /quotes/{id}?quantity=2` | Calculate a quote using Product Service data |
| Order | `POST /orders` | Save an order using `product_id` and `quantity` |
| Order | `GET /orders/{id}` | Retrieve the saved receipt |
| Both APIs | `GET /health` | Check that the API process responds |
| Both APIs | `GET /ready` | Check access to the service's database table |
| Both APIs | `GET /metrics` | Expose Prometheus metrics |

Compose exposes Product Service at http://localhost:5201 and Order Service at http://localhost:5202. Kubernetes API Services stay inside the cluster and are accessed through the storefront gateway.

To inspect recent Kubernetes orders:

```cmd
kubectl --context docker-desktop exec -n campus-bookstore deployment/orders-db -- psql -U bookstore -d bookstore_orders -P pager=off -c "SELECT id, product_name, quantity, created_at FROM orders ORDER BY id DESC LIMIT 5;"
```

## Where to find things

| Location | Contents |
| --- | --- |
| `product-service/`, `order-service/` | API code, schemas, unit tests and Dockerfiles |
| `frontend/` | Storefront, local illustrations/fonts and nginx gateway |
| `shared/` | API metrics and request logging |
| `compose.yaml`, `compose.test.yaml` | Local application and isolated test environments |
| `k8s/` | Application deployment, storage, configuration and security manifests |
| `infra/` | NetworkPolicy controller and monitoring namespace |
| `monitoring/` | Prometheus, Grafana, Loki, Alloy and dashboard configuration |
| `scripts/` | Deployment, setup, verification, scaling and demo helpers |
| `tests/` | Integration, end-to-end, browser, observability and deployment tests |
| `.github/workflows/ci.yml` | Automated build, test and Kubernetes deployment pipeline |
| [Presentation source](docs/PRESENTATION.md) | Architecture, functionality, deployment, challenges and learnings |

## Stop without losing your data

Close port-forward windows with Ctrl+C. That closes browser access while Kubernetes workloads continue running. Stop Compose separately:

```cmd
docker compose stop
docker compose -p campus-bookstore-tests -f compose.yaml -f compose.test.yaml stop
```

Quit Docker Desktop if you also want to stop the local cluster. Keep named volumes and PVCs so products and orders are available next time. Do not use `down --volumes` for a normal shutdown.
