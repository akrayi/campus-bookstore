# Campus Bookstore — presentation content

This is presentation source material. Show the running application alongside it.

## 1. Project and purpose

Campus Bookstore is a local microservices application for browsing products and placing
single-product orders in Canadian dollars. It demonstrates independent services, Docker,
Kubernetes, automated delivery, testing and observability.

## 2. Architecture

Use the architecture diagram and request sequence in [ARCHITECTURE.md](ARCHITECTURE.md).
The browser uses nginx as a same-origin gateway. Product Service owns SQLite; Order Service
owns PostgreSQL. Order Service obtains product names and prices through HTTP, not direct
access to the product database. Kubernetes Services provide DNS discovery.

## 3. Application functionality

Create a product, browse the catalog, choose quantity, request a server-calculated quote,
place an order and retrieve the saved receipt. Show the matching PostgreSQL row.
Prices use integer cents. Input validation rejects invalid quantities and prices.
The order stores the product name and unit price as a purchase-time snapshot.

## 4. Docker

Show the three Dockerfiles and compose.yaml. APIs use Python slim, the gateway uses nginx
Alpine, and application containers run without root. Compose defines health checks, database
initialization, environment-based credentials and persistent volumes. Automated tests use
separate ports and volumes from the demonstration application.

## 5. Kubernetes deployment

Show Deployments, ClusterIP Services, ConfigMaps, Secret references, PVCs and probes.
Order Service scales from one to three replicas using CPU HPA and uses RollingUpdate with
maxUnavailable=0. Product Service uses one SQLite replica and Recreate. PostgreSQL also
uses Recreate. Explain these as storage and availability tradeoffs.

## 6. Security

Show RBAC allowing the reader ServiceAccount to list pods but denying deletion.
Show enforced NetworkPolicies: Orders can reach Products and PostgreSQL; Products cannot
reach Orders or PostgreSQL. The gateway permits API traffic and limits requests.
Application pods do not mount Kubernetes API tokens. Credentials are not committed.

## 7. Testing and CI/CD

Show the Actions run for the presented commit: unit, integration and browser tests, followed
by deployment verification on a temporary Kind cluster. Then show publish-azure pushing
immutable images to ACR and committing desired versions to Git. Show Argo CD on AKS moving
the application to Synced and Healthy. The Azure route does not require a laptop runner.
Show the Istio ingress gateway and actual mTLS telemetry between the meshed API clients.

## 8. Monitoring and centralized logging

Use the Azure public bookstore address to generate traffic. In Grafana, show request rate,
latency, pod CPU/memory, HPA replicas and logs. Prometheus scrapes both API /metrics endpoints.
Alloy forwards application pod logs to Loki. Show real API targets UP and recent application logs.

## 9. Deployment strategy

Show the Order Service rolling restart and rollout status. Read the previously saved receipt
after the rollout. Explain that rolling restart demonstrates pod replacement using the configured
strategy; a new commit-tagged application deployment also changes the running image.
Do not claim that the SQLite Product Service supports zero-downtime updates.

## 10. Challenges and solutions

- Docker Compose and Kubernetes have separate databases: use the Kubernetes storefront for
  the final demonstration so its traffic appears in the Kubernetes monitoring stack.
- NetworkPolicy files require an enforcing controller: install kube-router in firewall-only mode
  and test denied connections as well as allowed ones.
- HPA requires resource metrics: install metrics-server and verify CPU metrics before loading the service.
- Successful CI alone does not prove deployment: the pipeline now deploys and verifies a real
  Kind cluster, while the laptop watcher records the tested and deployed SHA only after verification.
- SQLite is not a shared multi-replica database: keep Product Service at one replica with persistent storage.

## 11. Key learnings

Service boundaries include data ownership. Health and readiness have different purposes.
Automation should fail when deployment or verification fails. Kubernetes configuration must
be tested against a real cluster. Metrics and centralized logs explain distributed failures.

## 12. Working application

Use [AZURE-DEPLOYMENT.md](AZURE-DEPLOYMENT.md) to open the application, Argo CD and monitoring.
Demonstrate checkout, receipt persistence, security, scaling, monitoring and rolling updates.
Authentication, notifications, payment processing and a multi-item cart are outside this
implementation; the assignment lists example services and requires at least two functional services.
