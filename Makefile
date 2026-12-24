.PHONY: help network up up-batch up-monitor up-full down down-v build ps logs \
        smoke demo-fraud bench e2e \
        bootstrap lock dev-model seed-bronze medallion medallion-clean test test-fast format lint clean

# ==============================================================================
# Compose layout
#
# One file per concern, composed with -f. There is deliberately no
# docker-compose.yml: the file that used to sit there was a 555-line monolith that
# redefined Kafka, Flink, Spark, MinIO and Airflow — all of which infra.yml and
# batch.yml already provide — on a network of its own, so its containers could not
# see the rest of the platform.
#
#   infra    Kafka + Schema Registry, Flink, Spark/Iceberg, MinIO, Redis
#   apps     ingestion-api, scoring-api, feature-consumer, Kong
#   monitor  MLflow, Prometheus, Grafana, Jaeger, Superset
#   batch    Airflow (with its own Postgres + Redis)
#
# `make up` starts only what the end-to-end path needs. Airflow alone is six
# containers plus a Postgres and a Redis, and it schedules batch jobs — nothing on
# the streaming path waits for it. Spark is likewise batch-side. Start them
# explicitly when you want them.
#
# Kafka Connect is gone: Flink writes the bronze Iceberg table directly, so there is
# one streaming runtime instead of two.
# ==============================================================================
COMPOSE_DIR := platform/compose
NETWORK     := my_shared_network
COMPOSE := docker compose --env-file .env -p fraud

INFRA   := -f $(COMPOSE_DIR)/docker-compose.infra.yml
APPS    := -f $(COMPOSE_DIR)/docker-compose.apps.yml
MONITOR := -f $(COMPOSE_DIR)/docker-compose.monitor.yml
BATCH   := -f $(COMPOSE_DIR)/docker-compose.batch.yml

# MLflow is in CORE, not just MONITOR. The registry is not a dashboard — scoring-api
# loads its model FROM it (MODEL_SOURCE=registry), so it is a hard serving dependency.
# It lives in the monitor FILE for historical reasons; what matters is that `make up`
# starts it, because a scoring-api that cannot reach the registry does not serve.
CORE := $(INFRA) $(APPS) $(MONITOR)
FULL := $(INFRA) $(APPS) $(MONITOR) $(BATCH)

# The end-to-end streaming path, and nothing else:
#   producer -> Kafka(+Schema Registry) -> Flink -> Redis / Iceberg -> scoring-api
# postgres-catalog + minio are the Iceberg catalog and its object store, which the
# Flink sinks write to. `mc` seeds the bucket and exits.
# Naming the services explicitly is what keeps Prometheus/Grafana/Superset out of `up`
# even though the monitor file is now on the -f list.
STREAM_SERVICES := broker schema-registry topics-setup postgres-catalog minio mc redis \
                   flink-jobmanager flink-taskmanager flink-job-submitter \
                   mlflow-db mlflow \
                   fastapi-ingestion scoring-api feature-consumer

help:
	@echo "make bootstrap   - fetch model + regulatory texts (SOURCE=dir or https url)"
	@echo "make dev-model   - train a stand-in model when the real one is not available"
	@echo "make lock        - regenerate the pinned dependency sets"
	@echo "make up          - end-to-end streaming path only (no Airflow, no Spark)"
	@echo "make up-batch    - add Airflow"
	@echo "make up-monitor  - add MLflow, Prometheus, Grafana, Jaeger"
	@echo "make up-full     - everything"
	@echo "make down        - stop;  make down-v also deletes volumes"
	@echo "make ps / logs   - status, follow logs"
	@echo "make smoke       - wait until every service on the E2E path is /ready"
	@echo "make demo-fraud  - score an ordinary vs a money-mule transfer, live"
	@echo "make bench       - ingestion throughput (msg/s) at max producer rate"
	@echo "make e2e         - health-gate + Golden Path assertions against the live platform"
	@echo "make medallion   - seed bronze from the CSV, run bronze->silver->gold locally"
	@echo "make test        - full suite;  make test-fast skips Spark and Flink"

# Fetch the model and regulatory texts git does not carry, checking each checksum.
# SOURCE is a directory or an https base URL.
bootstrap:
	python tools/bootstrap_artifacts.py $(if $(SOURCE),--source $(SOURCE),--check)

# A stand-in model for a machine without the real one. Its scores mean nothing.
dev-model:
	PYTHONPATH=. python tools/make_dev_model.py

lock:
	tools/lock.sh

# Every compose file joins this network as `external`, so it must exist before any of
# them start. `|| true` because `network create` fails when it already exists.
network:
	@docker network create $(NETWORK) 2>/dev/null || true

up: network
	$(COMPOSE) $(CORE) up -d $(STREAM_SERVICES)
	@echo ""
	@echo "  ingestion  http://localhost:8000/ready"
	@echo "  scoring    http://localhost:8002/ready"
	@echo ""
	@echo "  replay transactions:  python tools/load_generator/src/main.py --tps 200"

up-batch: network
	$(COMPOSE) $(BATCH) up -d

up-monitor: network
	$(COMPOSE) $(MONITOR) up -d

up-full: network
	$(COMPOSE) $(FULL) up -d

down:
	$(COMPOSE) $(FULL) down

down-v:
	$(COMPOSE) $(FULL) down -v

build:
	$(COMPOSE) $(CORE) build

ps:
	$(COMPOSE) $(FULL) ps

logs:
	$(COMPOSE) $(CORE) logs -f

# ------------------------------------------------------------------------------
# Golden Path: prove the end-to-end path works, and keep proving it.
#
# These run on the HOST, not inside compose, so they need two things the containers
# get for free:
#   REDIS_HOST=localhost   — .env says `redis`, which only resolves inside the network
#   REDIS_PASSWORD         — make does not read .env; docker compose does
# ------------------------------------------------------------------------------
#   REDIS_PORT             — the container always listens on 6379, but the HOST publishes
#                            REDIS_HOST_PORT, which is not 6379 when something else owns it
#   API_KEY                — /decide is behind it, and it is no longer a literal in the test
HOST_REDIS = REDIS_HOST=localhost \
             REDIS_PORT="$(shell grep -E '^REDIS_HOST_PORT=' .env 2>/dev/null | cut -d= -f2- | grep . || echo 6379)" \
             REDIS_PASSWORD="$(shell grep -E '^REDIS_PASSWORD=' .env 2>/dev/null | cut -d= -f2-)" \
             API_KEY="$(shell grep -E '^API_KEY=' .env 2>/dev/null | cut -d= -f2-)"

# Block until every service is actually ready to serve, not merely started. Run this
# after `make up` before a demo or the E2E tests, or they race the platform coming up.
smoke:
	@bash scripts/healthcheck.sh

# Score an ordinary transfer and a money-mule transfer against the live service. Seeds
# the mule's state into Redis the way the pipeline does, then lets the model decide.
demo-fraud:
	@$(HOST_REDIS) PYTHONPATH=. python scripts/demo/inject_fraud.py

# Ingestion throughput: replay a window into Kafka with no pacing and report msg/s.
# ROWS bounds the in-memory sort; raise it for a longer, steadier measurement.
bench:
	python tools/load_generator/src/main.py --tps 0 --max-rows $(or $(ROWS),50000)

# The Golden Path gate: health-gate the platform, then assert a real fraud-shaped
# transaction is not approved and an ordinary one is. Skips cleanly when nothing is up.
e2e: smoke
	@$(HOST_REDIS) PYTHONPATH=. pytest tests/e2e -v

# ------------------------------------------------------------------------------
# Run the medallion on real rows, without the platform.
#
# Seeds a real Iceberg bronze table from the source CSV against a `hadoop` catalog in
# a temp directory — no broker, no MinIO, no Postgres — then runs bronze -> silver ->
# gold with the same job files the Airflow DAG submits. `make medallion-clean` deletes
# the lot; nothing else on the machine is touched.
#
# The Spark 3.5 image is deliberate: Iceberg publishes no runtime for the Spark 4.1
# behind this repo's pyspark, so the local venv cannot open an Iceberg table at all.
# ------------------------------------------------------------------------------
WAREHOUSE   := /tmp/fraud-warehouse
SPARK_IMAGE := apache/spark:3.5.1
ICEBERG_PKG := org.apache.iceberg:iceberg-spark-runtime-3.5_2.12:1.6.1
SPARK_RUN    = docker run --rm --user root \
	-v "$(PWD)":/w -v $(WAREHOUSE):$(WAREHOUSE) -v "$(HOME)/.ivy2":/root/.ivy2 -w /w \
	-e ICEBERG_CATALOG_TYPE=hadoop -e ICEBERG_WAREHOUSE=$(WAREHOUSE) -e PYTHONPATH=/w \
	$(SPARK_IMAGE) /opt/spark/bin/spark-submit --master 'local[2]' \
	--conf spark.jars.ivy=/root/.ivy2 --packages $(ICEBERG_PKG)

seed-bronze:
	@mkdir -p $(WAREHOUSE) && chmod 777 $(WAREHOUSE)
	$(SPARK_RUN) tools/seed_bronze.py --rows $(or $(ROWS),200000) --warehouse $(WAREHOUSE)

medallion: seed-bronze
	$(SPARK_RUN) pipelines/spark/bronze_to_silver.py
	$(SPARK_RUN) pipelines/spark/gold_features.py

# Spark runs as root in the container, so it owns everything it wrote into the bind
# mount, and a plain `rm -rf` fails with Permission denied. This is exactly how the
# root-owned `warehouse/` directory at the repo root came to need a sudo. Delete from
# inside a container that has the rights.
medallion-clean:
	@test -d $(WAREHOUSE) && docker run --rm --user root -v $(WAREHOUSE):/wh alpine \
		sh -c 'rm -rf /wh/..?* /wh/.[!.]* /wh/*' 2>/dev/null || true
	@rmdir $(WAREHOUSE) 2>/dev/null || true
	@echo "removed $(WAREHOUSE)"

test:
	pytest tests/ -v

# Spark and Flink sessions dominate the runtime; skip them for a quick loop.
test-fast:
	pytest tests/ -q --ignore=tests/unit/test_gold_features.py --ignore=tests/unit/test_flink_sql.py

format:
	black services/ tools/ pipelines/ ml/ libs/ tests/

lint:
	ruff check services/ tools/ pipelines/ ml/ libs/ tests/

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find . -type d -name ".pytest_cache" -exec rm -rf {} +
