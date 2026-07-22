"""
Load driver against both real endpoints — `POST /api/v1/decide` (serving) and
`POST /api/v1/transactions` (ingestion) — local sanity check AND the Azure Load Testing plan.
Runs unmodified in both places: Azure Load Testing has run Locust scripts natively since 2024,
so there is no separate JMeter plan to keep in sync with the schema anymore.

WHY THE PAYLOAD LOOKS THE WAY IT DOES
--------------------------------------
`TransactionRequest` (libs/schemas/pydantic_models/transaction.py) sets `extra="forbid"`: a field
that isn't in the model — `sender_account`, `amount_ngn`, `merchant_category`, anything from an
older schema revision — doesn't get ignored, it 422s the request. A load test built against a stale
schema doesn't measure latency; it measures how fast the service can reject malformed input. Every
field below is the real one, and `payment_format` is one of the seven values the API actually
accepts (`PAYMENT_FORMATS` in the same file). Both endpoints take the same `TransactionRequest`
contract — see tests/load/README.md for the round-trip check that keeps this file honest.

Local sanity check (Locust web UI, http://localhost:8089):
  docker compose -f platform/compose/docker-compose.dev.yml up -d
  API_KEY=fraud-detection-secret-key SERVING_HOST=http://localhost:8001 INGESTION_HOST=http://localhost:8000 \
    locust -f tests/load/locustfile.py

Stepped run for the Azure numbers (RPS/p50/p90/p99 at 50 -> 100 -> 200 -> 300 -> 500 users, the
shape StagedLoadShape below implements) — headless, no manual multi-run needed:
  API_KEY=<real key> SERVING_HOST=https://<serving-fqdn> INGESTION_HOST=https://<ingestion-fqdn> \
    locust -f tests/load/locustfile.py --headless --csv=report

Do NOT also pass `--host`: both classes set `host` explicitly (see the comment by their
definitions below), and Locust's runner overwrites every class's `host` with `--host`'s value
whenever it's passed, unconditionally — it is only actually required when a class has none.
"""
import os
import random
import uuid

from locust import HttpUser, LoadTestShape, between, task

API_KEY = os.getenv("API_KEY", "fraud-detection-secret-key")
# Ingestion is a separate Container App from serving, so it needs its own base URL — same reason
# the old JMeter plan carried INGESTION_HOST/INGESTION_PORT alongside SERVING_HOST.
#
# Both classes set `host` explicitly, and the run command must NOT also pass `--host`: Locust's

SERVING_HOST = os.getenv("SERVING_HOST", "http://localhost:8001")
INGESTION_HOST = os.getenv("INGESTION_HOST", "http://localhost:8000")

PAYMENT_FORMATS = ["ach", "bitcoin", "cash", "cheque", "credit card", "reinvestment", "wire"]
CURRENCIES = ["USD", "EUR", "GBP", "NGN"]
BANKS = [str(n) for n in range(1, 51)]


def random_transaction() -> dict:
    return {
        "transaction_id": f"loadtest-{uuid.uuid4().hex[:16]}",
        "from_bank": random.choice(BANKS),
        "from_account": f"ACC{random.randint(100_000, 999_999)}",
        "to_bank": random.choice(BANKS),
        "to_account": f"ACC{random.randint(100_000, 999_999)}",
        "amount_paid": round(random.uniform(10, 50_000), 2),
        "pay_currency": random.choice(CURRENCIES),
        "amount_received": round(random.uniform(10, 50_000), 2),
        "recv_currency": random.choice(CURRENCIES),
        "payment_format": random.choice(PAYMENT_FORMATS),
    }


class ScoringUser(HttpUser):
    """Hits the synchronous decision endpoint — the latency/RPS target."""

    host = SERVING_HOST
    weight = 2  # matches the old JMeter plan's 200:100 scoring:ingestion thread ratio
    wait_time = between(0.05, 0.2)

    def on_start(self):
        self.client.headers.update({"X-API-Key": API_KEY})

    @task
    def decide(self):
        self.client.post("/api/v1/decide", json=random_transaction(), name="/api/v1/decide")


class IngestionUser(HttpUser):
    """Hits the async ingestion endpoint — the throughput target."""

    host = INGESTION_HOST
    weight = 1
    wait_time = between(0.05, 0.2)

    def on_start(self):
        self.client.headers.update({"X-API-Key": API_KEY})

    @task
    def ingest(self):
        self.client.post(
            "/api/v1/transactions", json=random_transaction(), name="/api/v1/transactions")


class StagedLoadShape(LoadTestShape):
    """
    50 -> 100 -> 200 -> 300 -> 500 total users, 3 min each — the same 5 steps priced out in
    docs/azure_deploy_checklist.md (~$8.6 on Azure Load Testing's $0.15/VUh tier, $0 run locally).
    Only active in --headless mode; the web UI's own user/spawn-rate controls take over otherwise.
    """

    stages = [
        {"duration": 180, "users": 50, "spawn_rate": 10},
        {"duration": 360, "users": 100, "spawn_rate": 10},
        {"duration": 540, "users": 200, "spawn_rate": 10},
        {"duration": 720, "users": 300, "spawn_rate": 10},
        {"duration": 900, "users": 500, "spawn_rate": 10},
    ]

    def tick(self):
        run_time = self.get_run_time()
        for stage in self.stages:
            if run_time < stage["duration"]:
                return (stage["users"], stage["spawn_rate"])
        return None
