"""
Contract tests for the ingestion API against transaction_v2.avsc.

These assert the things that silently break the whole downstream pipeline when
they regress:
  - the Kafka key is the sender NODE (bank+account), not the bare account;
  - a naive event_time is interpreted as UTC, not the host's local zone;
  - whatever we publish actually encodes against the Avro schema on disk;
  - a failed produce leaves a JSON-serialisable payload in the DLQ.
The Kafka producer is faked; the Avro schema is the real one.
"""
import io
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import fastavro
import pytest
from fastapi.testclient import TestClient

import services.ingestion_api.src.services.kafka_service as kafka_service
from services.ingestion_api.src.core.config import settings
from services.ingestion_api.src.main import app

REPO_ROOT = Path(__file__).resolve().parents[2]
AVRO_SCHEMA = fastavro.parse_schema(
    json.loads((REPO_ROOT / "libs" / "schemas" / "avro" / "transaction_v2.avsc").read_text())
)

VALID_TRANSACTION = {
    "event_time": "2022-09-01T00:17:00",
    "from_bank": "020",
    "from_account": "800104D70",
    "to_bank": "03196",
    "to_account": "800107150",
    "amount_paid": 6794.63,
    "pay_currency": "US Dollar",
    "amount_received": 6794.63,
    "recv_currency": "US Dollar",
    "payment_format": "Reinvestment",
}


@pytest.fixture(autouse=True)
def _schema_on_disk(monkeypatch):
    """The lifespan now fails fast on a missing schema, so point it at the real one."""
    monkeypatch.setenv("AVRO_SCHEMA_PATH",
                       str(REPO_ROOT / "libs" / "schemas" / "avro" / "transaction_v2.avsc"))
    monkeypatch.setattr(kafka_service.SchemaRegistryClient, "register_schema",
                        lambda *_args, **_kwargs: 1)


@pytest.fixture
def produced():
    """Yield (client, captured_produce_kwargs, fake_producer)."""
    captured = {}

    def produce(**kw):
        captured.update(kw)
        kw["on_delivery"](None, MagicMock())        # the broker acknowledges

    fake = MagicMock()
    fake.produce.side_effect = produce
    fake.poll.side_effect = lambda _timeout: time.sleep(0.01)
    with TestClient(app, raise_server_exceptions=False) as client:
        # Swap the real producer (built, but never connected) for a fake.
        kafka_service.producer = fake
        yield client, captured, fake


def post(client, payload):
    return client.post("/api/v1/transactions", json=payload,
                       headers={"X-API-Key": settings.API_KEY})


def test_health_check(produced):
    client, _, _ = produced
    assert client.get("/health").json() == {"status": "UP"}


def test_ready_when_producer_exists(produced):
    client, _, _ = produced
    assert client.get("/ready").status_code == 200


def test_not_ready_without_a_producer(produced):
    client, _, _ = produced
    kafka_service.producer = None
    # Liveness stays UP (restarting would not fix a broker outage) but readiness
    # must go 503 so the load balancer stops sending requests we cannot publish.
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 503


def test_startup_fails_fast_on_a_missing_schema(monkeypatch):
    monkeypatch.setenv("AVRO_SCHEMA_PATH", "/nonexistent/transaction_v2.avsc")
    # Silently starting with producer=None served /health as UP and then raised
    # AttributeError on every publish. The container must refuse to come up.
    with pytest.raises(FileNotFoundError):
        with TestClient(app):
            pass


def test_missing_api_key_is_rejected(produced):
    client, _, _ = produced
    assert client.post("/api/v1/transactions", json=VALID_TRANSACTION).status_code == 403


def test_transaction_id_is_derived_and_returned(produced):
    client, captured, _ = produced
    body = post(client, VALID_TRANSACTION).json()

    # The AML source has no id column, so the API derives one; the caller needs it
    # back to correlate traces and to make a retry idempotent.
    assert body["transaction_id"]
    assert captured["value"]["transaction_id"] == body["transaction_id"]


def test_transaction_id_is_deterministic(produced):
    client, _, _ = produced
    first = post(client, VALID_TRANSACTION).json()["transaction_id"]
    second = post(client, VALID_TRANSACTION).json()["transaction_id"]
    assert first == second


def test_kafka_key_is_the_sender_node(produced):
    client, captured, _ = produced
    post(client, VALID_TRANSACTION)

    # Account numbers repeat across banks: keying on "800104D70" alone would merge
    # two distinct accounts into one partition and corrupt per-sender velocity.
    assert captured["key"] == "020_800104D70"


def test_naive_event_time_is_read_as_utc(produced):
    client, captured, _ = produced
    post(client, VALID_TRANSACTION)

    expected = int(datetime(2022, 9, 1, 0, 17, tzinfo=timezone.utc).timestamp() * 1000)
    assert captured["value"]["event_time"] == expected


def test_unknown_label_serialises_as_false(produced):
    client, captured, _ = produced
    post(client, VALID_TRANSACTION)

    # is_laundering is unknown during live ingestion, but Avro wants a bool.
    assert captured["value"]["is_laundering"] is False


def test_published_record_matches_the_avro_schema(produced):
    client, captured, _ = produced
    post(client, VALID_TRANSACTION)

    fastavro.schemaless_writer(io.BytesIO(), AVRO_SCHEMA, captured["value"])


@pytest.mark.parametrize("field,value", [
    ("payment_format", "Carrier Pigeon"),   # not one of the seven real formats
    ("amount_paid", -1.0),                  # gt=0
    ("from_account", ""),                   # min_length=1
])
def test_contract_violations_are_rejected(produced, field, value):
    client, _, fake = produced
    assert post(client, {**VALID_TRANSACTION, field: value}).status_code == 422
    fake.produce.assert_not_called()


def test_produce_failure_writes_to_dlq(produced, monkeypatch):
    client, _, fake = produced
    fake.produce.side_effect = BufferError("Local: Queue full")

    dlq_calls = []
    monkeypatch.setattr(kafka_service, "write_to_dlq", lambda **kw: dlq_calls.append(kw))

    response = post(client, VALID_TRANSACTION)

    assert response.status_code == 503
    assert len(dlq_calls) == 1
    payload = dlq_calls[0]["transaction"]
    assert payload["from_account"] == "800104D70"
    # Must be JSON-serialisable: the DLQ is a JSON file, and a stray datetime here
    # is what silently turns DLQ replay into "recovered 0 messages".
    json.dumps(payload)


def test_a_transaction_the_broker_rejects_is_not_reported_as_accepted(produced, monkeypatch):
    """B11: the API answered 202 first and published afterwards."""
    client, _, fake = produced
    fake.produce.side_effect = lambda **kw: kw["on_delivery"]("Broker: Not enough replicas", None)
    dlq_calls = []
    monkeypatch.setattr(kafka_service, "write_to_dlq", lambda **kw: dlq_calls.append(kw))

    response = post(client, VALID_TRANSACTION)

    assert response.status_code == 503
    assert response.json()["status"] == "not_accepted"
    assert "retry-after" in response.headers
    assert len(dlq_calls) == 1


def test_silence_from_the_broker_is_a_failure(produced, monkeypatch):
    client, _, fake = produced
    fake.produce.side_effect = lambda **kw: None
    monkeypatch.setattr(kafka_service, "PUBLISH_TIMEOUT_S", 0.05)
    monkeypatch.setattr(kafka_service, "write_to_dlq", lambda **kw: None)

    assert post(client, VALID_TRANSACTION).status_code == 503


def test_a_hanging_schema_registry_does_not_hang_the_caller(produced, monkeypatch):
    client, _, fake = produced
    monkeypatch.setattr(kafka_service, "PUBLISH_TIMEOUT_S", 0.05)
    monkeypatch.setattr(kafka_service, "write_to_dlq", lambda **kw: None)
    fake.produce.side_effect = lambda **_: time.sleep(1)

    started = time.monotonic()
    assert post(client, VALID_TRANSACTION).status_code == 503
    assert time.monotonic() - started < 0.8
