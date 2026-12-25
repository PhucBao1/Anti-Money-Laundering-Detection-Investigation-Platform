# **AML Fraud Detection Platform**
- [**AML Fraud Detection Platform**](#aml-fraud-detection-platform)
  - [I. Overview](#i-overview)
  - [II. Run the platform locally with Docker Compose](#ii-run-the-platform-locally-with-docker-compose)
  - [III. Data & feature pipeline: Bronze → Silver → Gold](#iii-data--feature-pipeline-bronze--silver--gold)
  - [IV. Train the model: LightGBM + GraphSAGE](#iv-train-the-model-lightgbm--graphsage)
  - [V. Deploy to Azure with Terraform](#v-deploy-to-azure-with-terraform)
      - [1. Provision the infrastructure](#1-provision-the-infrastructure)
      - [2. What runs where](#2-what-runs-where)
      - [3. Observability (optional)](#3-observability-optional)
  - [VI. CI/CD with GitHub Actions](#vi-cicd-with-github-actions)
  - [VII. LLM investigation layer](#vii-llm-investigation-layer)
  - [VIII. Demo & evaluate performance of the system](#viii-demo--evaluate-performance-of-the-system)
      - [1. Score a transaction live](#1-score-a-transaction-live)
      - [2. Throughput & latency](#2-throughput--latency)
      - [3. Model quality](#3-model-quality)

## I. Overview

Real-time anti-money-laundering detection:
streaming ingestion, a graph-augmented LightGBM + GraphSAGE model, and an LLM-driven
investigation layer, deployed and load-tested on Azure Container Apps. The image below shows the
overall system architecture:

![Architecture Overview](docs/image/Overview-architecture.svg)

**Technology:**
* Ingestion: FastAPI · Apache Kafka (Confluent, Avro + Schema Registry) · Kong Gateway
* Stream processing: Apache Flink 1.19
* Batch / lakehouse: Apache Spark 3.5 · Apache Iceberg · dbt · Great Expectations
* Graph: Neo4j
* Feature store: Feast (offline: Iceberg+Spark, online: Redis)
* Model governance: MLflow Registry · promotion/blend/eval gates
* Serving: FastAPI
* Investigation / GenAI: LangGraph multi-agent supervisor · RAG (pgvector) · DeepEval
* Orchestration: Apache Airflow
* Observability: Prometheus · Grafana · Jaeger (OpenTelemetry) · Azure Application Insights
* Cloud: Azure Container Apps (KEDA autoscale) · Event Hubs · Managed Redis · Postgres Flexible +
  pgvector · Key Vault · ACR — Terraform
* CI/CD: GitHub Actions

**Machine Learning Models:**
* Tabular: LightGBM, 27-feature contract, isotonic calibration + margin ranking
* Graph: PyTorch GraphSAGE — embeddings feed LightGBM as features (91-feature variant)
* LLM: self-hosted, OpenAI-compatible — vLLM (GPU) / Ollama (CPU dev)

**Data Source:**
* [IBM AML Transactions dataset](https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml) (HI-Medium, ~32M transactions)
* Regulatory corpus for RAG: FATF + FinCEN text

**Project Structure**
```txt
  ├── services/
  │    ├── ingestion_api/         /* FastAPI — receives transactions, produces to Kafka */
  │    ├── model_serving/         /* FastAPI — LightGBM+GNN inference */
  │    ├── streaming_engine/      /* Flink — velocity features */
  │    ├── feature_materializer/  /* nightly Feast/Redis materialization */
  │    ├── case_manager/          /* investigation API, LangGraph multi-agent, RAG QA, eval */
  │    └── schema_registry/
  ├── frontend/                    /* Next.js investigation console, browser tests */
  ├── ml/
  │    ├── aml/                   /* LightGBM + GraphSAGE training, calibration */
  │    ├── gates/                 /* blend and promotion gates */
  │    └── evaluation/ feature_repo/
  ├── pipelines/
  │    ├── spark/                 /* bronze→silver→gold, Iceberg */
  │    ├── graph/                 /* ring / money-mule detection */
  │    ├── jobs/                  /* backfills, replays, loads into Redis and Neo4j */
  │    └── dbt/ quality/ rag/ airflow/
  ├── platform/
  │    ├── compose/               /* docker-compose.{infra,apps,cases,monitor,batch,graph,llm}.yml */
  │    └── iac/azure/             /* Terraform */
  ├── libs/fincrime_core/          /* contracts, features, scoring */
  ├── tools/                       /* developer tools: env, artifacts, load generator */
  ├── tests/{unit,integration,chaos,load}/
  └── notebooks/                    /* Kaggle training + LLM eval notebooks */
```

## II. Run the platform locally with Docker Compose

First time only — create `.env` with random secrets, then fetch the model (or train a stand-in):
```bash
make env
make bootstrap SOURCE=/path/to/artifacts   # or: make dev-model
```

The smallest useful set, about 2.5 GB: a transfer is scored and opens a case.
```bash
make up-core
make e2e
```
Then open http://localhost:3100 and sign in as `lan.investigator` (the other demo users are in
`platform/infra/keycloak/fincrime-realm.json`) with `DEMO_USER_PASSWORD` from `.env`.

Alerts are grouped into one case per customer. Load the bank's customer file so that all of a
customer's accounts count as one:
```bash
make parties PARTIES=data/HI-Medium_accounts.csv
```

Search every transfer for money that came back to where it started, and open cases for the
strangest 20 rings a day. `make transfers` first builds the history investigators look up:
```bash
make transfers && make rings
```

With streaming features (Flink) and the lakehouse, about 3 GB more:
```bash
make up
```

Add batch (Airflow):
```bash
make up-batch
```

Add observability (MLflow, Prometheus, Grafana, Jaeger):
```bash
make up-monitor
```

Or everything at once:
```bash
make up-full
```

Wait for every service to report `/ready`:
```bash
make smoke
```

`make e2e-outages` stops Kafka, the database and the services in turn, and checks that every flagged
transfer still reaches a case.

Ingestion API runs at `localhost:8000`, the scoring API at `localhost:8002`, the case API at
`localhost:8003`, Keycloak at `localhost:8180`, Kong's single entry point at `localhost:8080`, MLflow at `localhost:5000`, Grafana at `localhost:3000`, Jaeger at
`localhost:16686`.

#### Neo4j — the transaction graph

![Neo4j transaction graph overview](docs/image/Overview_Neo4j.png)

![Neo4j fraud ring — 3-hop cycle](docs/image/Neo4j_3hop.png)
> `MATCH path = (a:Account {accountId: "0237304_80E8C8A20"})-[:PAID*3]->(a) RETURN path`

![Neo4j fraud ring — real 12-hop cycle from IBM's own ground truth](docs/image/Neo4j_12hop.png)
> `MATCH path = (a:Account {accountId: "0121523_80D1BD2F0"})-[:PAID*12]->(a) RETURN path` — this
> is the exact cycle `HI-Medium_Patterns.txt` labels as laundering, closed in 152ms.

Tear down with `make down` (`make down-v` also deletes volumes).

## III. Data & feature pipeline: Bronze → Silver → Gold

Seed the lakehouse from the IBM AML CSV and run bronze→silver→gold:
```bash
make medallion
```

## IV. Train the model: LightGBM + GraphSAGE

Training runs on Kaggle (GPU needed for the GNN):
```bash
python -m ml.aml.train_gbm       # LightGBM baseline — logs to MLflow experiment "aml_lgbm"
python -m ml.aml.gnn              # GraphSAGE embeddings
python -m fincrime_core.scoring.calibration      # isotonic calibration + margin ranker
```

![MLflow experiment runs](docs/image/Mlflow_1.png)

![MLflow run detail — artifacts and registered model](docs/image/Mlflow_2.png)

## V. Deploy to Azure with Terraform

#### 1. Provision the infrastructure
```bash
cd platform/iac/azure
terraform init
terraform apply
```

![Azure resource group overview — every Container App listed by name](docs/image/Azure_container_apps.png)

![Container Apps replica count under load — KEDA scaling `serving` up to 10 replicas](docs/image/Azure_replica.png)

#### 2. What runs where

`ingestion` (receives `/api/v1/transactions`, produces to Event Hubs), `serving`
(`/api/v1/decide` — LightGBM+GNN inference), `case_manager` + `case_manager_consumer`
(investigation API + triage consumer), `vllm` (LLM serving, GPU), `embed` (embedding model
serving), `streaming_engine` (Flink velocity features), `feature_materializer` (nightly Feast →
Redis), and `gnn_materialize` — a Container App **Job**, not a long-running app, for the nightly
GNN embedding refresh.

#### 3. Observability (optional)
```bash
terraform apply -var="deploy_grafana=true"
```

Two dashboards ship in `platform/iac/azure/grafana-dashboards/`:

![Grafana — Business/Customer Impact dashboard](docs/image/Grafana_business_1.png)

![Grafana — Business/Customer Impact dashboard, continued](docs/image/Grafana_business_2.png)

![Grafana — Ops/Technical dashboard](docs/image/Grafana_ops_1.png)

![Grafana — Ops/Technical dashboard, continued](docs/image/Grafana_ops_2.png)

Application Insights / Log Analytics are always on regardless of `deploy_grafana` (every service
exports OpenTelemetry spans there).

## VI. CI/CD with GitHub Actions

`.github/workflows/ci.yml` runs five jobs: `lint` (`ruff check` and the import rules in `.importlinter`, blocking), `test` (unit + chaos +
integration, blocking), `flink` (Flink SQL against the real planner), `llm-eval` (narrative
golden-set gate, blocking, plus a RAG/DeepEval gate that's currently advisory), and `images`
(`docker build` per service).

## VII. LLM investigation layer

Graph-grounded triage narrative + RAG compliance assistant (cites FATF/FinCEN text) behind
guardrails that discard any write-up naming a fact not in the evidence pack. Self-hosted (vLLM /
Ollama), one `LLM_BASE_URL` interface.

Run the eval (`uv pip install --no-deps -e .` once, so the packages under `src/` resolve):
```bash
python -m case_manager.eval.gate                           # narrative golden set
python -m case_manager.eval.rag_eval                       # RAG golden set (DeepEval)
```

Or on Kaggle GPU (vLLM): `notebooks/kaggle_llm_eval.ipynb`.

![AI investigation — triage narrative + RAG compliance answer, live](docs/image/AI_investigation.gif)

## VIII. Demo & evaluate performance of the system

#### 1. Score a transaction live

```bash
curl -X POST http://localhost:8002/api/v1/decide \
  -H "X-API-Key: ${API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{
    "from_bank": "011",
    "from_account": "8000ECC90",
    "to_bank": "011",
    "to_account": "8000ECC90",
    "amount_paid": 4500000.00,
    "pay_currency": "US Dollar",
    "amount_received": 4500000.00,
    "recv_currency": "US Dollar",
    "payment_format": "Wire",
    "event_time": "2026-01-15T02:15:00Z"
  }'
```

Or:
```bash
make demo-fraud
```

![Demo: scoring API live — ordinary transfer vs. money-mule transfer](docs/image/Model_api.gif)

#### 2. Throughput & latency

Figure below shows the throughput and latency of a real load test on Azure Container Apps
(`tests/load/locustfile.py`), a staged ramp from 50 to 500 concurrent users over 15 minutes.

The system sustains roughly 1,300 requests/second at peak with p50 latency staying under 152ms
through every stage of the ramp. Errors that do appear above ~800 RPS come from the app's own
per-IP rate limiter engaging, not from the infrastructure falling behind.

#### 3. Model quality

Holding the analyst alert budget fixed and comparing the two models at that shared point (rather
than at their own separately-chosen thresholds) is what makes this comparison fair — graph
features measurably improve how many real cases get caught for the same amount of analyst review.

---
