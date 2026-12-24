# The compute. Container Apps, not AKS, and the reason is the demo's whole shape: Container Apps
# scale to ZERO when idle (so the bill between demo runs is ~nothing) and autoscale on HTTP
# concurrency via KEDA WITHOUT a cluster to run, patch, or pay for. The autoscaling is also the
# story — the RPS/latency numbers are measured while KEDA fans the scoring app from 1 replica to N
# under a load test, which is the distributed-serving skill on display.
#
# Every app runs as the user-assigned managed identity: it pulls its image from ACR and reads its
# secrets from Key Vault as that identity, so no registry password and no vault key live in an env
# var. Secrets that a container genuinely needs (the Kafka SASL string, the Redis key) are mounted
# from Key Vault by reference, resolved at start, never in the template in the clear.

resource "azurerm_container_app_environment" "this" {
  name                       = "${var.name}-cae"
  resource_group_name        = var.resource_group_name
  location                   = var.location
  log_analytics_workspace_id = var.log_analytics_workspace_id
  tags                       = var.tags

  # Workload Profiles (v2) is the default environment shape now — declared explicitly rather than
  # relying on an implicit default, so a GPU profile can sit alongside the CPU one without surprises.
  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }

  # Serverless GPU: billed per-second, ACTIVE usage only (no idle charge) — the one Azure resource
  # in this stack that is genuinely free between requests, which is exactly what deploy-measure-
  # destroy wants. BOTH `minimum_count` AND `maximum_count` are DELIBERATELY OMITTED — a currently-
  # open provider bug (hashicorp/terraform-provider-azurerm#31763) means the API rejects EITHER
  # property outright for this exact profile type ("WorkloadProfilePropertyNotSupported:
  # MinimumCount" on create, "...MaximumCount" on update), confirmed live: the CLI
  # (`az containerapp env workload-profile add`, no count flags at all) succeeds where Terraform's
  # provider does not, because it sends neither field. If this block still fails at apply time,
  # that bug is why; the fallback is `deploy_llm_gpu = false` (see variables.tf), which keeps the
  # platform fully working on CPU only.
  dynamic "workload_profile" {
    for_each = var.deploy_llm_gpu ? [1] : []
    content {
      name                  = "gpu-t4"
      workload_profile_type = "Consumption-GPU-NC8as-T4"
    }
  }
}

# A small Azure Files share to hand the GNN materialization job a real embeddings parquet — there is
# no live training pipeline on Azure to produce one (that happens on Kaggle/local, see ml/aml/), so
# this is the hand-off point: upload the trained parquet here once, the job reads it from here every
# run. Living on the SAME storage account as the lakehouse keeps the resource count down.
resource "azurerm_storage_share" "gnn_handoff" {
  name               = "gnn-embeddings"
  storage_account_id = var.lake_storage_account_id
  quota              = 5 # GB — a 2.07M x 32-dim float32 embedding table is a few hundred MB
}

# --------------------------------------------------------------------------------------------------
# model-serving  —  the LATENCY / RPS target. External ingress, scales on concurrent requests.
# --------------------------------------------------------------------------------------------------
resource "azurerm_container_app" "serving" {
  name                         = "${var.name}-serving"
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }

  registry {
    server   = var.acr_login_server
    identity = var.identity_id
  }

  secret {
    name                = "redis-key"
    key_vault_secret_id = var.secret_ids["redis-key"]
    identity            = var.identity_id
  }
  secret {
    name                = "api-key"
    key_vault_secret_id = var.secret_ids["api-key"]
    identity            = var.identity_id
  }
  secret {
    name                = "kafka-connection"
    key_vault_secret_id = var.secret_ids["kafka-connection"]
    identity            = var.identity_id
  }

  ingress {
    external_enabled = true
    target_port      = 8001
    transport        = "http"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 1  # keep one warm so the p99 is inference, not a cold start
    max_replicas = 10 # the headroom KEDA uses under load — the autoscaling the demo shows

    container {
      name   = "serving"
      image  = "${var.acr_login_server}/model-serving:${var.image_tag}"
      cpu    = 2.0
      memory = "4Gi"

      env {
        name  = "REDIS_HOST"
        value = var.redis_hostname
      }
      env {
        name  = "REDIS_PORT"
        value = tostring(var.redis_ssl_port)
      }
      env {
        name        = "REDIS_PASSWORD"
        secret_name = "redis-key"
      }
      env {
        name  = "REDIS_SSL"
        value = "true"
      }
      env {
        name  = "FEAST_REPO_PATH"
        value = "ml/feature_repo/serving"
      }
      env {
        name  = "MODEL_SOURCE"
        value = "file"
      }
      env {
        name        = "API_KEY"
        secret_name = "api-key"
      }

      env {
        name  = "KAFKA_BOOTSTRAP_SERVERS"
        value = var.kafka_bootstrap
      }
      env {
        name        = "KAFKA_SASL_PASSWORD"
        secret_name = "kafka-connection"
      }
      env {
        name  = "KAFKA_SECURITY_PROTOCOL"
        value = "SASL_SSL"
      }
      env {
        name  = "APPLICATIONINSIGHTS_CONNECTION_STRING"
        value = var.app_insights_connection_string
      }
    }

    # KEDA: add a replica for every 50 concurrent in-flight requests. This is what turns a load test
    # into a horizontal-scaling demo instead of one saturated container.
    http_scale_rule {
      name                = "concurrency"
      concurrent_requests = 50
    }
  }
}

# --------------------------------------------------------------------------------------------------
# ingestion-api  —  the THROUGHPUT target. External ingress, publishes to Event Hubs (Kafka API).
# --------------------------------------------------------------------------------------------------
resource "azurerm_container_app" "ingestion" {
  name                         = "${var.name}-ingestion"
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }

  registry {
    server   = var.acr_login_server
    identity = var.identity_id
  }

  secret {
    name                = "kafka-connection"
    key_vault_secret_id = var.secret_ids["kafka-connection"]
    identity            = var.identity_id
  }
  secret {
    name                = "api-key"
    key_vault_secret_id = var.secret_ids["api-key"]
    identity            = var.identity_id
  }

  ingress {
    external_enabled = true
    target_port      = 8000
    transport        = "http"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 1
    max_replicas = 10

    container {
      name   = "ingestion"
      image  = "${var.acr_login_server}/ingestion-api:${var.image_tag}"
      cpu    = 0.5
      memory = "1Gi"

      env {
        name  = "KAFKA_BROKERS"
        value = var.kafka_bootstrap
      }
      # Event Hubs' Kafka endpoint is SASL_SSL / PLAIN, username the literal "$ConnectionString".
      env {
        name        = "KAFKA_SASL_PASSWORD"
        secret_name = "kafka-connection"
      }
      env {
        name  = "KAFKA_SECURITY_PROTOCOL"
        value = "SASL_SSL"
      }
      env {
        name  = "SCHEMA_REGISTRY_URL"
        value = "https://${azurerm_container_app.schema_registry.ingress[0].fqdn}"
      }
      env {
        name        = "API_KEY"
        secret_name = "api-key"
      }
      env {
        name  = "APPLICATIONINSIGHTS_CONNECTION_STRING"
        value = var.app_insights_connection_string
      }
    }

    http_scale_rule {
      name                = "concurrency"
      concurrent_requests = 30
    }
  }
}

# --------------------------------------------------------------------------------------------------
# case-manager  —  internal only. Consumes decisions, opens cases, runs the RAG investigation.
# --------------------------------------------------------------------------------------------------
resource "azurerm_container_app" "case_manager" {
  name                         = "${var.name}-casemgr"
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }

  registry {
    server   = var.acr_login_server
    identity = var.identity_id
  }

  secret {
    name                = "cases-dsn"
    key_vault_secret_id = var.secret_ids["cases-dsn"]
    identity            = var.identity_id
  }
  secret {
    name                = "kafka-connection"
    key_vault_secret_id = var.secret_ids["kafka-connection"]
    identity            = var.identity_id
  }

  # Internal ingress: the case API is for operators inside the environment, not the public internet.
  ingress {
    external_enabled = false
    target_port      = 8002
    transport        = "http"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 1
    max_replicas = 3

    container {
      name   = "casemgr"
      image  = "${var.acr_login_server}/case-manager:${var.image_tag}"
      cpu    = 0.5
      memory = "1Gi"

      env {
        name        = "CASES_DSN"
        secret_name = "cases-dsn"
      }
      env {
        name  = "OIDC_ISSUER"
        value = var.oidc_issuer
      }
      env {
        name  = "OIDC_JWKS_URL"
        value = "${var.oidc_issuer}/protocol/openid-connect/certs"
      }
      env {
        name  = "KAFKA_BROKERS"
        value = var.kafka_bootstrap
      }
      env {
        name        = "KAFKA_SASL_PASSWORD"
        secret_name = "kafka-connection"
      }
      env {
        name  = "LLM_ENABLED"
        value = tostring(var.deploy_llm)
      }
      # Chat/generation: vLLM on GPU when it deployed cleanly, the CPU embed app's Ollama otherwise
      # (it carries a small qwen2.5:3b as exactly this fallback — see the embed app below). One
      # config switch, no code change, if the GPU workload profile's known provider bug bites.
      env {
        name = "LLM_BASE_URL"
        # https, not http — Container Apps 301-redirects internal http traffic to https even
        # between two apps in the same environment, and the openai SDK does not follow a redirect
        # on a POST (confirmed live: curl -v shows `301 Moved Permanently` -> https on the exact
        # same FQDN). Calling https directly skips the redirect instead of relying on a client
        # that won't follow it.
        value = !var.deploy_llm ? "" : (
          var.deploy_llm_gpu
          ? "https://${azurerm_container_app.vllm[0].ingress[0].fqdn}/v1"
          : "https://${azurerm_container_app.embed[0].ingress[0].fqdn}/v1"
        )
      }
      env {
        name  = "LLM_MODEL"
        value = var.deploy_llm_gpu ? "Qwen/Qwen2.5-7B-Instruct-AWQ" : "qwen2.5:3b-instruct"
      }
      # Embeddings ALWAYS go to the CPU embed app — bge-m3 is small, latency-insensitive next to a
      # chat response, and running it on GPU would just burn expensive GPU-seconds for no benefit.
      env {
        name  = "LLM_EMBED_BASE_URL"
        value = var.deploy_llm ? "https://${azurerm_container_app.embed[0].ingress[0].fqdn}/v1" : ""
      }
      env {
        name  = "REG_EMBED_MODEL"
        value = "bge-m3"
      }
      env {
        name  = "APPLICATIONINSIGHTS_CONNECTION_STRING"
        value = var.app_insights_connection_string
      }
    }
  }
}

# --------------------------------------------------------------------------------------------------
# case-manager-consumer  —  THE PROCESS THAT ACTUALLY OPENS CASES AND RUNS THE AGENT.
#
# api.py (above) only answers queries about cases that already exist. The Kafka consumer
# (consumer.py) is what reads fraud.decisions.audit, opens a case for every REVIEW/BLOCK, calls the
# graph for the ring, and invokes the LangGraph agent (investigate()) — same image as case-manager,
# different command, no ingress (it is a worker, not an API).
#
# Skipping this app is the single easiest way to demo an "empty" LLM tier on Azure: the case store
# stays empty, investigate() never runs once, and every agent/LLM/RAG metric on the CV reads zero —
# not because anything is broken, but because nothing ever asked it to do anything.
# --------------------------------------------------------------------------------------------------
resource "azurerm_container_app" "case_manager_consumer" {
  name                         = "${var.name}-casemgr-consumer"
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }

  registry {
    server   = var.acr_login_server
    identity = var.identity_id
  }

  secret {
    name                = "cases-dsn"
    key_vault_secret_id = var.secret_ids["cases-dsn"]
    identity            = var.identity_id
  }
  secret {
    name                = "kafka-connection"
    key_vault_secret_id = var.secret_ids["kafka-connection"]
    identity            = var.identity_id
  }
  secret {
    name                = "sample-seed"
    key_vault_secret_id = var.secret_ids["sample-seed"]
    identity            = var.identity_id
  }

  template {
    # A Kafka consumer group member: exactly one, always on (scale-to-zero would stop consuming
    # entirely, and this is not an HTTP app KEDA can scale on request concurrency anyway).
    min_replicas = 1
    max_replicas = 1

    container {
      name    = "consumer"
      image   = "${var.acr_login_server}/case-manager:${var.image_tag}"
      cpu     = 0.5
      memory  = "1Gi"
      command = ["python", "-m", "case_manager.consumer"]

      env {
        name        = "CASES_DSN"
        secret_name = "cases-dsn"
      }
      env {
        name        = "SAMPLE_SEED"
        secret_name = "sample-seed"
      }
      env {
        name  = "KAFKA_BROKERS"
        value = var.kafka_bootstrap
      }
      env {
        name        = "KAFKA_SASL_PASSWORD"
        secret_name = "kafka-connection"
      }
      env {
        name  = "KAFKA_SECURITY_PROTOCOL"
        value = "SASL_SSL"
      }
      env {
        name  = "LLM_ENABLED"
        value = tostring(var.deploy_llm)
      }
      env {
        name = "LLM_BASE_URL"
        # https, not http — Container Apps 301-redirects internal http traffic to https even
        # between two apps in the same environment, and the openai SDK does not follow a redirect
        # on a POST (confirmed live: curl -v shows `301 Moved Permanently` -> https on the exact
        # same FQDN). Calling https directly skips the redirect instead of relying on a client
        # that won't follow it.
        value = !var.deploy_llm ? "" : (
          var.deploy_llm_gpu
          ? "https://${azurerm_container_app.vllm[0].ingress[0].fqdn}/v1"
          : "https://${azurerm_container_app.embed[0].ingress[0].fqdn}/v1"
        )
      }
      env {
        name  = "LLM_MODEL"
        value = var.deploy_llm_gpu ? "Qwen/Qwen2.5-7B-Instruct-AWQ" : "qwen2.5:3b-instruct"
      }
      env {
        name  = "LLM_EMBED_BASE_URL"
        value = var.deploy_llm ? "https://${azurerm_container_app.embed[0].ingress[0].fqdn}/v1" : ""
      }
      env {
        name  = "REG_EMBED_MODEL"
        value = "bge-m3"
      }
      env {
        name  = "APPLICATIONINSIGHTS_CONNECTION_STRING"
        value = var.app_insights_connection_string
      }
    }
  }
}

# --------------------------------------------------------------------------------------------------
# embed  —  self-hosted embeddings (bge-m3), CPU, always-on when the LLM tier is enabled. Also
# carries a small qwen2.5:3b as the LLM_BASE_URL fallback if deploy_llm_gpu=false (see case-manager
# above) — Ollama can hold both because neither is large; this is the path that already worked
# end-to-end in the local proof-of-concept, kept as insurance under the new GPU-primary design.
# --------------------------------------------------------------------------------------------------
resource "azurerm_container_app" "embed" {
  count = var.deploy_llm ? 1 : 0

  name                         = "${var.name}-embed"
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }

  ingress {
    external_enabled = false
    target_port      = 11434
    transport        = "http"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 1
    max_replicas = 1 # one model server; this path is not load-tested

    container {
      name   = "ollama"
      image  = "ollama/ollama:0.5.7" # public image; no ACR pull needed
      cpu    = 2.0
      memory = "4Gi" # bge-m3 + qwen2.5:3b fallback, both quantised/small

      env {
        name  = "OLLAMA_MAX_LOADED_MODELS"
        value = "2" # bge-m3 (embed) + qwen2.5:3b (fallback chat), both resident
      }
      env {
        name  = "OLLAMA_KEEP_ALIVE"
        value = "60m"
      }
    }
  }
}

# --------------------------------------------------------------------------------------------------
# vllm  —  self-hosted CHAT generation on GPU. THE thing the vLLM metrics on the CV come from:
# continuous batching, PagedAttention, real tokens/sec under concurrency — none of which a CPU
# Ollama container can demonstrate. Internal only; the case-manager is its only caller.
# --------------------------------------------------------------------------------------------------
resource "azurerm_container_app" "vllm" {
  count = (var.deploy_llm && var.deploy_llm_gpu) ? 1 : 0

  name                         = "${var.name}-vllm"
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "gpu-t4"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }

  ingress {
    external_enabled = false # only the case manager talks to it, from inside the environment
    target_port      = 8000  # vLLM's own OpenAI-compatible server default
    transport        = "http"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    # Serverless GPU billed per-second, active only — scale-to-zero is the point, not a compromise.
    # The first request after idle pays a cold-start (image pull + HF model download + CUDA init);
    # subsequent requests in the same window are the real vLLM numbers.
    min_replicas = 0
    max_replicas = 3 # matches the gpu-t4 workload profile's maximum_count above

    container {
      name  = "vllm"
      image = "vllm/vllm-openai:latest" # public image; no ACR pull needed
      # NC8as-T4: 8 vCPU / 56 GiB alongside the 1x T4 (16GB VRAM) — a GPU workload profile hands the
      # whole node to the app that claims it, so this container requests all of it.
      cpu    = 8.0
      memory = "56Gi"

      args = [
        "--model", "Qwen/Qwen2.5-7B-Instruct-AWQ",
        "--quantization", "awq",
        "--max-model-len", "8192",
        "--gpu-memory-utilization", "0.90",
        "--enable-prefix-caching", # the prompt-caching story — same static system prompt every call
        "--max-num-seqs", "64",
      ]

      env {
        name  = "APPLICATIONINSIGHTS_CONNECTION_STRING"
        value = var.app_insights_connection_string
      }
    }

    # KEDA: vLLM already batches many concurrent requests well INSIDE one replica (--max-num-seqs
    # 128 above) — the threshold here is deliberately higher than serving's (50) so a second T4
    # only spins up once load genuinely exceeds what one GPU's continuous batching absorbs, not on
    # every small burst. This is the horizontal half of the distributed-serving story; the batching
    # flag above is the vertical half.
    http_scale_rule {
      name                = "concurrency"
      concurrent_requests = 80
    }
  }
}

# --------------------------------------------------------------------------------------------------
# schema-registry  —  Confluent Schema Registry, for the Avro contract on transactions.raw. A thin
# wrapper image (services/schema_registry/) over the public one: the base image has no way to build
# SASL_SSL's JAAS config from a secret, so a custom entrypoint does it at container start. Internal
# only — ingestion and streaming-engine are its only callers.
# --------------------------------------------------------------------------------------------------
resource "azurerm_container_app" "schema_registry" {
  name                         = "${var.name}-schema-registry"
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }

  registry {
    server   = var.acr_login_server
    identity = var.identity_id
  }

  secret {
    name                = "kafka-connection"
    key_vault_secret_id = var.secret_ids["kafka-connection"]
    identity            = var.identity_id
  }

  ingress {
    external_enabled = false
    target_port      = 8081
    transport        = "http"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 1 # queried synchronously on every ingest/streaming read; cannot scale to zero
    max_replicas = 1

    container {
      name   = "schema-registry"
      image  = "${var.acr_login_server}/schema-registry:${var.image_tag}"
      cpu    = 0.5
      memory = "1Gi"

      env {
        name  = "SCHEMA_REGISTRY_HOST_NAME"
        value = "${var.name}-schema-registry"
      }
      env {
        name  = "SCHEMA_REGISTRY_LISTENERS"
        value = "http://0.0.0.0:8081"
      }
      env {
        name  = "SCHEMA_REGISTRY_KAFKASTORE_BOOTSTRAP_SERVERS"
        value = var.kafka_bootstrap
      }
      env {
        # Default is "_schemas" — Event Hub names cannot start with "_", so the topic Terraform
        # actually created ("schemas-store", see modules/messaging/main.tf) is named explicitly.
        name  = "SCHEMA_REGISTRY_KAFKASTORE_TOPIC"
        value = "schemas-store"
      }
      env {
        name        = "KAFKA_SASL_PASSWORD"
        secret_name = "kafka-connection"
      }
      env {
        name  = "KAFKA_SECURITY_PROTOCOL"
        value = "SASL_SSL"
      }
    }
  }
}

# --------------------------------------------------------------------------------------------------
# streaming-engine  —  real-time feature engineering (velocity/fan-in/account-state), Kafka to Kafka.
#
# EMBEDDED EXECUTION, NOT A JOBMANAGER/TASKMANAGER CLUSTER. Flink's JobManager<->TaskManager RPC is
# a binary Pekko/Akka protocol on its own ports (6123 RPC, plus a data-shuffle range) — Container
# Apps ingress is an HTTP/TCP reverse proxy with ONE target_port per app, not raw pod networking, and
# the azurerm provider does not yet expose the ARM API's multi-port ingress even where the platform
# might support it. Rather than fight that, this runs `python main.py` directly: PyFlink's
# `StreamExecutionEnvironment.get_execution_environment()` creates a local, in-process MiniCluster
# when not submitted via `flink run`, so the job needs no inter-process RPC at all — every network
# call it makes is OUTBOUND (Kafka, Schema Registry), which Container Apps handles the normal way.
# Trade: no distributed TaskManagers, no separate Flink Web UI. For proving the feature engineering
# itself runs for real on Azure, that trade is the right one; a genuinely distributed Flink cluster
# belongs on AKS, where pod-to-pod TCP is native, not Container Apps.
#
# ICEBERG_ENABLED=false: no Iceberg REST/JDBC catalog is deployed on Azure, and this job's Iceberg
# jars speak the S3 API, which the ADLS Gen2 lake storage account does not. main.py skips every
# Iceberg-touching statement when this is false — see its own comment for the full reasoning.
# --------------------------------------------------------------------------------------------------
resource "azurerm_container_app" "streaming_engine" {
  name                         = "${var.name}-streaming"
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }

  registry {
    server   = var.acr_login_server
    identity = var.identity_id
  }

  secret {
    name                = "kafka-connection"
    key_vault_secret_id = var.secret_ids["kafka-connection"]
    identity            = var.identity_id
  }

  template {
    # A streaming job, not an HTTP service: exactly one instance, always on. Two replicas would
    # each consume the same Kafka partitions independently under one group id and double-count
    # every window — this is not the horizontally-scalable half of the platform.
    min_replicas = 1
    max_replicas = 1

    container {
      name  = "streaming-engine"
      image = "${var.acr_login_server}/streaming-engine:${var.image_tag}"
      # Consumption tier CPU:memory ratio is fixed at 1:2 — 2.0/4Gi, not 1.0/4Gi, is the minimum
      # that gets 4Gi (PyFlink's embedded MiniCluster + RocksDB state, no separate TaskManager).
      cpu     = 2.0
      memory  = "4Gi"
      command = ["python3", "services/streaming_engine/src/streaming_engine/main.py"]

      env {
        name  = "KAFKA_BOOTSTRAP_SERVERS"
        value = var.kafka_bootstrap
      }
      env {
        name        = "KAFKA_SASL_PASSWORD"
        secret_name = "kafka-connection"
      }
      env {
        name  = "KAFKA_SECURITY_PROTOCOL"
        value = "SASL_SSL"
      }
      env {
        name  = "SCHEMA_REGISTRY_URL"
        value = "https://${azurerm_container_app.schema_registry.ingress[0].fqdn}"
      }
      env {
        name  = "ICEBERG_ENABLED"
        value = "false"
      }
    }
  }
}

# --------------------------------------------------------------------------------------------------
# feature-materializer  —  the other half of "online features actually work": streaming-engine
# writes velocity/fan-in/account-state to KAFKA, not Redis directly (see its module docstring); this
# consumes those three topics and HSETs them into the same Redis serving reads from. Without this,
# streaming-engine can run perfectly and Redis still never sees a real feature.
# --------------------------------------------------------------------------------------------------
resource "azurerm_container_app" "feature_materializer" {
  name                         = "${var.name}-feature-mat"
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }

  registry {
    server   = var.acr_login_server
    identity = var.identity_id
  }

  secret {
    name                = "kafka-connection"
    key_vault_secret_id = var.secret_ids["kafka-connection"]
    identity            = var.identity_id
  }
  secret {
    name                = "redis-key"
    key_vault_secret_id = var.secret_ids["redis-key"]
    identity            = var.identity_id
  }

  template {
    min_replicas = 1 # a Kafka consumer group member: always on, same reasoning as case-manager-consumer
    max_replicas = 1

    container {
      name   = "feature-materializer"
      image  = "${var.acr_login_server}/feature-materializer:${var.image_tag}"
      cpu    = 0.5
      memory = "1Gi"

      env {
        name  = "KAFKA_BROKERS"
        value = var.kafka_bootstrap
      }
      env {
        name        = "KAFKA_SASL_PASSWORD"
        secret_name = "kafka-connection"
      }
      env {
        name  = "KAFKA_SECURITY_PROTOCOL"
        value = "SASL_SSL"
      }
      env {
        name  = "REDIS_HOST"
        value = var.redis_hostname
      }
      env {
        name  = "REDIS_PORT"
        value = tostring(var.redis_ssl_port)
      }
      env {
        name        = "REDIS_PASSWORD"
        secret_name = "redis-key"
      }
      env {
        name  = "REDIS_SSL"
        value = "true"
      }
    }
  }
}

# --------------------------------------------------------------------------------------------------
# gnn-materialize  —  Container App JOB (not an always-on app): loads a trained GraphSAGE embedding
# table into Redis. Manually triggered, once, after the parquet lands in the Azure Files share above
# — there is no live GNN training pipeline on Azure (training happens on Kaggle/local; see
# ml/aml/temporal_embeddings.py), so this job's only role is the LAST MILE: parquet -> Redis.
#
# WITHOUT this, every scoring request on Azure is a 100% GNN cold-start / cache-miss — the graph
# story would be invisible in the demo metrics, scored as if the platform had no GNN feature at all.
# --------------------------------------------------------------------------------------------------
resource "azurerm_container_app_job" "gnn_materialize" {
  count = var.deploy_llm ? 1 : 0 # gated with the rest of the ML tier, not a hard dependency of it

  name                         = "${var.name}-gnn-materialize"
  resource_group_name          = var.resource_group_name
  location                     = var.location
  container_app_environment_id = azurerm_container_app_environment.this.id
  workload_profile_name        = "Consumption"
  replica_timeout_in_seconds   = 1800 # 2.07M accounts, batched — generous ceiling, not the expectation
  replica_retry_limit          = 1
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }

  registry {
    server   = var.acr_login_server
    identity = var.identity_id
  }

  secret {
    name                = "redis-key"
    key_vault_secret_id = var.secret_ids["redis-key"]
    identity            = var.identity_id
  }

  # Manual: `az containerapp job start -n <name> -g <rg>` after uploading the parquet — this is a
  # deliberate hand-triggered step in the runbook (docs/azure_deploy_checklist.md), not a schedule,
  # because a demo session runs it exactly once.
  manual_trigger_config {
    parallelism              = 1
    replica_completion_count = 1
  }

  template {
    container {
      name   = "gnn-materialize"
      image  = "${var.acr_login_server}/model-serving:${var.image_tag}" # reuses the image; has ml/ + libs/
      cpu    = 1.0
      memory = "2Gi"
      # The image's own ENTRYPOINT/CMD runs uvicorn; override it to run the batch script instead.
      command = ["python", "-m", "pipelines.jobs.materialize_gnn_embeddings",
      "--embeddings", "/mnt/gnn/embeddings.parquet"]

      env {
        name  = "REDIS_HOST"
        value = var.redis_hostname
      }
      env {
        name  = "REDIS_PORT"
        value = tostring(var.redis_ssl_port)
      }
      env {
        name        = "REDIS_PASSWORD"
        secret_name = "redis-key"
      }
      env {
        name  = "REDIS_SSL"
        value = "true"
      }

      volume_mounts {
        name = "gnn-handoff"
        path = "/mnt/gnn"
      }
    }

    volume {
      name         = "gnn-handoff"
      storage_type = "AzureFile"
      storage_name = azurerm_container_app_environment_storage.gnn_handoff.name
    }
  }
}

# Registers the Azure Files share (created above) as a mountable volume source in the environment —
# a Container App/Job volume can only reference storage the environment already knows about.
resource "azurerm_container_app_environment_storage" "gnn_handoff" {
  name                         = "gnn-handoff"
  container_app_environment_id = azurerm_container_app_environment.this.id
  account_name                 = var.lake_storage_account_name
  share_name                   = azurerm_storage_share.gnn_handoff.name
  access_key                   = var.lake_storage_account_key
  access_mode                  = "ReadOnly"
}
