.PHONY: help env bootstrap dev-model parties transfers rule-history rings guidance assistant-eval api-client console-test console-e2e lock up-core up up-dev up-batch up-monitor up-full down \
        down-v build ps logs smoke demo-fraud bench e2e e2e-outages seed-bronze medallion medallion-clean \
        test test-fast format lint clean

# One compose file per concern, combined with -f. There is no default docker-compose.yml, because
# Docker would pick it up implicitly.
#
#   infra    Kafka, schema registry, Flink, Iceberg catalog, object store, Spark, Redis
#   apps     ingestion, scoring, feature materializer, Kong
#   cases    case manager, its database, Keycloak
#   monitor  MLflow, Prometheus, Grafana, Jaeger, Superset
#   batch    Airflow, with its own Postgres and Redis
#   graph    Neo4j
COMPOSE_DIR := platform/compose
COMPOSE := docker compose --env-file .env -p fincrime

compose_file = -f $(COMPOSE_DIR)/docker-compose.$(1).yml
# First-party packages, for everything that runs on the host.
export PYTHONPATH := .:libs/fincrime_core/src:$(subst $() $(),:,$(wildcard services/*/src))

CORE    := $(call compose_file,infra) $(call compose_file,apps) $(call compose_file,cases)
MONITOR := $(call compose_file,monitor)
BATCH   := $(call compose_file,batch)
FULL    := $(CORE) $(MONITOR) $(BATCH) $(call compose_file,graph)

# From a transaction to a case on someone's queue. About 2.5 GB of memory.
CORE_SERVICES := broker topics-setup schema-registry redis \
                 ingestion-api scoring-api feature-consumer \
                 cases-db keycloak case-manager case-consumer assistant console
# Flink and the lakehouse it writes. About 3 GB more.
STREAM_SERVICES := $(CORE_SERVICES) postgres-catalog object-store bucket-setup \
                   flink-jobmanager flink-taskmanager flink-job-submitter

help:
	@echo "make env         - create .env with random secrets (keeps existing values)"
	@echo "make bootstrap   - fetch model + regulatory texts (SOURCE=dir or https url)"
	@echo "make dev-model   - train a stand-in model when the real one is not available"
	@echo "make transfers   - build the transfer history investigators read"
	@echo "make rule-history - build what rule changes are replayed on"
	@echo "make rings       - find rings across every transfer and open cases"
	@echo "make guidance    - load the regulators' texts the assistant may cite"
	@echo "make assistant-eval - grade the assistant on 56 cases; costs about 0.13 USD"
	@echo "make api-client  - regenerate the console's client from the case API"
	@echo "make console-test / console-e2e - check the console; e2e needs up-core"
	@echo "make lock        - regenerate the pinned dependency sets"
	@echo "make up-core     - transaction -> score -> case; the smallest useful set"
	@echo "make up          - up-core plus Flink and the lakehouse"
	@echo "make up-dev      - up-core with hot reload"
	@echo "make up-batch    - add Airflow"
	@echo "make up-monitor  - add MLflow, Prometheus, Grafana, Jaeger"
	@echo "make up-full     - everything"
	@echo "make down        - stop;  make down-v also deletes volumes"
	@echo "make ps / logs   - status, follow logs"
	@echo "make smoke       - wait until every service on the E2E path is /ready"
	@echo "make demo-fraud  - score an ordinary vs a money-mule transfer, live"
	@echo "make bench       - ingestion throughput (msg/s) at max producer rate"
	@echo "make e2e         - health-gate + end-to-end assertions against the live platform"
	@echo "make e2e-outages - stop Kafka, the database... and check no case is lost"
	@echo "make medallion   - seed bronze from the CSV, run bronze->silver->gold locally"
	@echo "make test        - full suite;  make test-fast skips Spark and Flink"

env:
	python3 tools/make_env.py

# Fetch the model and regulatory texts git does not carry, checking each checksum.
# SOURCE is a directory or an https base URL.
bootstrap:
	python tools/bootstrap_artifacts.py $(if $(SOURCE),--source $(SOURCE),--check)

# A stand-in model for a machine without the real one. Its scores mean nothing. The empty chunks
# file only lets the case-manager image build.
dev-model:
	python tools/make_dev_model.py
	@mkdir -p data/regulatory && touch data/regulatory/chunks.jsonl

# Load the bank's customer file, so alerts are grouped by customer instead of by account.
PARTIES ?= data/HI-Medium_accounts.csv
parties:
	$(COMPOSE) $(CORE) exec -T case-manager python -m case_manager.parties /dev/stdin < $(PARTIES)

# The transfer history investigators read, from the gold parquet. Takes about 3 minutes.
transfers:
	python -m pipelines.jobs.build_transfers --source $(or $(GOLD),data/gold_parquet)

# What rule changes are replayed on, with what each transfer turned out to be. Takes a minute.
rule-history:
	python -m pipelines.jobs.build_rule_history --source $(or $(GOLD),data/gold_parquet)

# Search every transfer for money that came back, and open cases. PER_DAY caps the alerts a day.
rings:
	python -m pipelines.graph.scan_rings --transfers $(or $(GOLD),data/gold_parquet) \
		--per-day $(or $(PER_DAY),20) --out data/rings.jsonl
	$(COMPOSE) $(CORE) exec -T case-manager python -m case_manager.rings /dev/stdin < data/rings.jsonl

# Costs a fraction of a cent, once.
guidance:
	$(COMPOSE) $(CORE) exec -T assistant python -m case_manager.regulatory

# Calls the real model. HELD_OUT=1 grades the 24 cases kept apart: use them to report, not to tune.
assistant-eval:
	@$(RUN_WITH_ENV) python -m case_manager.eval.run $(if $(HELD_OUT),--held-out)

# Regenerate the console's typed client after changing the case API.
api-client:
	python tools/export_openapi.py
	cd frontend && pnpm gen:api

console-test:
	cd frontend && pnpm install --frozen-lockfile && pnpm typecheck && pnpm lint && pnpm test

# Drives a real browser against the running platform.
console-e2e:
	@$(RUN_WITH_ENV) python -m tests.e2e.open_cases 5
	@python -m tests.e2e.rule_history add
	@(cd frontend && python3 ../tools/with_env.py pnpm e2e); code=$$?; \
		python -m tests.e2e.rule_history remove; exit $$code

lock:
	tools/lock.sh

up-core: | data/transfers data/rule_history
	$(COMPOSE) $(CORE) up -d --build $(CORE_SERVICES)

# Made here, or Docker would create them as root.
data/transfers data/rule_history:
	mkdir -p $@

up: | data/transfers data/rule_history
	$(COMPOSE) $(CORE) up -d --build $(STREAM_SERVICES)

up-dev:
	$(COMPOSE) $(CORE) $(call compose_file,dev) up -d --build $(CORE_SERVICES)

up-batch:
	$(COMPOSE) $(CORE) $(BATCH) up -d

up-monitor:
	$(COMPOSE) $(MONITOR) up -d

up-full:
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

# These run on the host, so they use the published ports from .env.
RUN_WITH_ENV = python3 tools/with_env.py

# Block until every service is actually ready to serve, not merely started. Run this
# after `make up` before a demo or the E2E tests, or they race the platform coming up.
smoke:
	@$(RUN_WITH_ENV) bash scripts/healthcheck.sh

# Score an ordinary transfer and a money-mule transfer against the live service. Seeds
# the mule's state into Redis the way the pipeline does, then lets the model decide.
demo-fraud:
	@$(RUN_WITH_ENV) python scripts/demo/inject_fraud.py

# Ingestion throughput: replay a window into Kafka with no pacing and report msg/s.
# ROWS bounds the in-memory sort; raise it for a longer, steadier measurement.
bench:
	python tools/load_generator/src/main.py --tps 0 --max-rows $(or $(ROWS),50000)

# The Golden Path gate: health-gate the platform, then assert a real fraud-shaped
# transaction is not approved and an ordinary one is. Skips cleanly when nothing is up.
e2e: smoke
	@$(RUN_WITH_ENV) pytest tests/e2e -v

# Stops and restarts containers of this platform to prove no flagged transfer loses its case.
e2e-outages: smoke
	@E2E_OUTAGES=1 $(RUN_WITH_ENV) pytest tests/e2e/test_nothing_is_lost.py -v

# ------------------------------------------------------------------------------
# Run the medallion on real rows, without the platform.
#
# Seeds a real Iceberg bronze table from the source CSV against a `hadoop` catalog in
# a temp directory — no broker, no object store, no Postgres — then runs bronze -> silver ->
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
	-e ICEBERG_CATALOG_TYPE=hadoop -e ICEBERG_WAREHOUSE=$(WAREHOUSE) -e PYTHONPATH=/w:/w/libs/fincrime_core/src \
	$(SPARK_IMAGE) /opt/spark/bin/spark-submit --master 'local[2]' \
	--conf spark.jars.ivy=/root/.ivy2 --packages $(ICEBERG_PKG)

seed-bronze:
	@mkdir -p $(WAREHOUSE) && chmod 777 $(WAREHOUSE)
	$(SPARK_RUN) pipelines/jobs/seed_bronze.py --rows $(or $(ROWS),200000) --warehouse $(WAREHOUSE)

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
	lint-imports

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find . -type d -name ".pytest_cache" -exec rm -rf {} +
