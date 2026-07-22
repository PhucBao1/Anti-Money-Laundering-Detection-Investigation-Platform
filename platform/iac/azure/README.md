# Azure deployment — deploy · measure · destroy

Terraform for a **cost-bounded, throwaway** deployment of the fraud platform whose only job is to
produce **real cloud metrics** — RPS, p99 latency, ingestion throughput — and then be torn down. It
is not a production environment and does not pretend to be one (see *What this is not*).

## What it stands up, and which skill each piece demonstrates

| Resource | Azure service | Hat | Cost control |
|---|---|---|---|
| Serving + ingestion + case-manager + case-manager-consumer | **Container Apps** (KEDA autoscale) | MLOps · distributed serving · SRE | CPU apps `min_replicas=1`, scale out under load |
| Chat generation (qwen2.5) | **Container Apps serverless GPU (T4)**, running vLLM | MLOps · distributed LLM serving | `min_replicas=0`, billed per-second, active only |
| Embeddings (bge-m3) + CPU chat fallback | **Container Apps** (CPU, Ollama) | LLMOps | small, always-on |
| GNN embedding load (one-shot) | **Container App Job** | MLOps · batch | manual trigger, runs once |
| Ingestion transport | **Event Hubs** (Kafka API) | DE · streaming | Standard, 1 TU |
| Online feature store | **Azure Cache for Redis** | low-latency serving | Basic C0 |
| Cases + RAG corpus | **Postgres Flexible + pgvector** | DE · LLMOps | Burstable B1ms |
| Lakehouse + GNN embedding hand-off | **Storage / ADLS Gen2 + Azure Files** | DE · big data | LRS, pay-per-GB |
| Images | **Container Registry** | platform | Basic |
| Secrets + identity | **Key Vault + user-assigned Managed Identity** | security | RBAC, no static creds |
| Metrics + traces | **Log Analytics + Application Insights** (OpenTelemetry) | SRE · observability | 1 GB/day cap |
| Dashboards | **Azure Managed Grafana** | SRE · observability | Essential tier |
| Load generation | **Azure Load Testing** | performance eng | pay-per-run |
| IaC + guardrail | **Terraform + Consumption Budget** | platform · FinOps | 50/80/100% alerts |

The metrics come from the **serving** and **ingestion** endpoints for RPS/latency/throughput, and
from **vLLM** for generation throughput/TTFT — vLLM is now a real, separate GPU workload, not a
CPU afterthought. Full metric list and how to capture each one:
[`docs/azure_deploy_checklist.md`](../../../docs/azure_deploy_checklist.md).

### The one security decision that carries the rest
Every Container App runs as a **user-assigned managed identity**. It pulls images from ACR, reads
secrets from Key Vault, and connects to Postgres as that identity — Azure AD issues short-lived
tokens, so there is no registry password and no vault key in a container env var to leak. Secrets a
container genuinely needs (the Event Hubs SASL string, the Redis key, the DB DSN) are mounted from
Key Vault *by reference*, resolved at start. The Postgres admin password is **generated** by
Terraform and written only to Key Vault — it is never in a tfvars file or a plan output.

## Prerequisites

- `terraform >= 1.9`, `az` CLI logged in (`az login`), Docker to build/push images.
- A subscription with the **$200 free credit** (or any pay-as-you-go). Put its id in `terraform.tfvars`.

## Deploy

```bash
cd platform/iac/azure
cp terraform.tfvars.example terraform.tfvars    # set subscription_id + budget email
terraform init
terraform apply                                  # ~10-12 min (Postgres + Event Hubs are the slow ones)
```

If the first apply fails writing a Key Vault secret with a **403**, wait a minute and re-run — the
operator's "Secrets Officer" role assignment can lag a moment behind the vault. The second apply is
idempotent and completes.

### Push images and bootstrap the schema (once)

```bash
ACR=$(terraform output -raw acr_login_server)
az acr login --name "${ACR%%.*}"
# build + push each service image the apps expect:
docker build -t $ACR/model-serving:latest -f services/model_serving/Dockerfile . && docker push $ACR/model-serving:latest
docker build -t $ACR/ingestion-api:latest -f services/ingestion_api/Dockerfile . && docker push $ACR/ingestion-api:latest
docker build -t $ACR/case-manager:latest -f services/case_manager/Dockerfile   . && docker push $ACR/case-manager:latest
# the same case-manager image serves BOTH the case-manager app (api.py) and case-manager-consumer
# (consumer.py) — they differ only in the command Terraform sets, no separate build.
# vllm and embed pull PUBLIC images directly (vllm/vllm-openai, ollama/ollama) — nothing to push.

# create the schema + load the RAG corpus once (admin creds are in Key Vault):
PGHOST=$(terraform output -raw postgres_fqdn)
# psql "postgresql://amladmin:<from-key-vault>@$PGHOST:5432/fraud_cases?sslmode=require" ...
# then: python -m services.case_manager.src.regulatory   (CASES_DSN pointed at $PGHOST)
```

## Measure

```bash
terraform output serving_url      # the latency / RPS target
terraform output ingestion_url    # the throughput target
```

Upload a JMeter plan (or a URL test) to the **Azure Load Testing** resource
(`terraform output load_test_name`) and run it. It ramps virtual users from Azure's own generators —
in-region, so the p99 it reports is the service's, not the internet's — and returns RPS, p50/p90/p99
response time, and error rate. Watch the **serving** app fan from 1 replica toward 10 in the portal
as KEDA reacts to concurrency: that graph *is* the distributed-serving story. App Insights holds the
latency percentiles and the dependency map.

## Destroy — the important part

```bash
terraform destroy                 # removes everything; the RG ends empty
# emergency, if state is lost:
az group delete -n $(terraform output -raw resource_group) --yes --no-wait
```

The budget alerts (50/80/100% actual + a forecast alert) are the tripwire that catches a forgotten
`destroy` before it eats the credit. Everything is in **one resource group** so a single delete takes
all of it.

## What this is not

A production environment. It deliberately takes shortcuts a bank never would, each a documented
demo trade-off, not an oversight:

- **Postgres firewall = "allow Azure services"** instead of a private VNet + private endpoint. The
  production answer is network isolation; the demo skips a NAT gateway's worth of cost and setup.
- **No zone-redundant HA**, single-replica Redis, 1-day Event Hubs retention — a server that lives an
  afternoon does not need failover or a week of replay.
- **Local Terraform state** — simplest correct thing for a throwaway. A team switches to the azurerm
  remote backend (commented in `versions.tf`): remote state with locking is the real answer.
- **vLLM/embed on Container Apps with ephemeral storage** — both re-pull their model on cold start
  (HuggingFace for vLLM, Ollama's own registry for embed). Fine for a session that runs once; a
  model that must survive restarts mounts a persistent volume instead.
- **GNN embeddings are hand-carried, not pipelined** — there is no live training job on Azure; the
  Container App Job loads a parquet someone uploaded to the Azure Files share. See
  `docs/azure_deploy_checklist.md` for the upload step.
- **Custom Prometheus business counters don't reach Grafana automatically** — Container Apps has no
  pod-level Prometheus service discovery (unlike AKS); a scrape only samples one replica. HTTP
  latency/RPS/errors DO reach Grafana (via the Azure Monitor OpenTelemetry exporter); counters like
  `llm_ungrounded_total` need a direct `/metrics` curl for a demo screenshot.

These are the boundary between *portfolio demo* and *bank-grade*, and the roadmap's Track 3 is where
they get closed.
