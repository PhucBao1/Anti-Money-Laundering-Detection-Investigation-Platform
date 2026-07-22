import logging
from datetime import datetime, timezone

from contextlib import asynccontextmanager
import os
from confluent_kafka import SerializingProducer
from confluent_kafka.serialization import StringSerializer
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroSerializer

from services.ingestion_api.src.core.config import settings
from services.ingestion_api.src.core.metrics import (
    KAFKA_STATUS_GAUGE,
    DLQ_ERROR_COUNTER
)
from services.ingestion_api.src.services.dlq_service import write_to_dlq

logger = logging.getLogger(__name__)


producer = None

def is_ready() -> bool:
    """Readiness: can this pod actually publish? Distinct from liveness."""
    return producer is not None


@asynccontextmanager
async def lifespan(app):
    global producer
    try:
        SCHEMA_PATH = os.getenv("AVRO_SCHEMA_PATH", "/app/libs/schemas/avro/transaction_v2.avsc")

        with open(SCHEMA_PATH, "r") as f:
            schema_str = f.read()


        schema_registry_client = SchemaRegistryClient(
            {
                "url": settings.SCHEMA_REGISTRY_URL
            }
        )


        avro_serializer = AvroSerializer(
            schema_registry_client,
            schema_str
        )

        key_serializer = StringSerializer("utf_8")


        producer_config = {
            "bootstrap.servers": settings.KAFKA_BROKERS,
            "key.serializer": key_serializer,
            "value.serializer": avro_serializer,
            "acks": "all",
            "linger.ms": 5,
            # Default is 300000 (5 minutes) — a message librdkafka cannot deliver retries
            # silently for that long before the on_delivery callback ever fires. Found live: an
            # earlier producer misconfiguration took 5+ minutes to surface as a DLQ entry, which
            # looked exactly like data silently vanishing. 15s is still generous for a transient
            # broker hiccup, and turns a real misconfiguration into a fast, loud failure.
            "message.timeout.ms": 15000,
            # NOT compression.type=gzip (or any codec). Event Hubs' Kafka endpoint rejects any
            # compressed batch that carries the Confluent Avro wire format with
            # UNSUPPORTED_FOR_MESSAGE_FORMAT — confirmed with a real Avro producer run in-network
            # against the live broker (uncompressed: delivered; gzip: rejected). enable.idempotence
            # was the original (wrong) suspect — a follow-up run proved idempotent + uncompressed
            # delivers fine, so compression alone is the actual constraint.
            "client.id": "fraud-ingestion-api"
        }
        if settings.KAFKA_SECURITY_PROTOCOL == "SASL_SSL":
            producer_config.update({
                "security.protocol": "SASL_SSL",
                "sasl.mechanism": "PLAIN",
                "sasl.username": "$ConnectionString",
                "sasl.password": settings.KAFKA_SASL_PASSWORD,
            })

        producer = SerializingProducer(producer_config)


        KAFKA_STATUS_GAUGE.set(1)
        logger.info("🚀 Kafka Producer started!")

    except Exception as e:
        KAFKA_STATUS_GAUGE.set(0)
        logger.error(f"❌ Kafka init failed, refusing to start: {e}")
        raise

    yield  # FastAPI app start

    # Shutdown
    if producer:
        logger.info("⏳ Flushing Kafka buffer before shutdown...")
        producer.flush(10)
        logger.info("✅ Kafka producer shutdown safely!")

def _make_delivery_callback(transaction: dict):
    """
    Bind the original transaction dict into the delivery callback.
    confluent-kafka's on_delivery signature is fixed at (err, msg) — msg
    only exposes the serialized Avro bytes, not the source dict — so the
    only way to recover a DLQ-replayable payload is a per-call closure.
    """
    def _on_delivery(err, msg):
        if err:
            DLQ_ERROR_COUNTER.inc()
            KAFKA_STATUS_GAUGE.set(0)

            logger.error(f"Kafka delivery failed: {err}")

            write_to_dlq(topic=msg.topic(), error=str(err), transaction=transaction)

        else:
            KAFKA_STATUS_GAUGE.set(1)

    return _on_delivery


def _to_avro(transaction: dict) -> dict:
    """
    Coerce a TransactionRequest dump into exactly what transaction_v2.avsc accepts.

    event_time: the contract stores UTC epoch millis. A naive datetime is treated
    as UTC — `.timestamp()` on a naive value would silently apply the host's local
    offset, so an API pod in Asia/Ho_Chi_Minh would stamp events 7 hours early and
    Flink would drop them as late.

    is_laundering: optional on the wire (unknown during live ingestion) but a plain
    boolean in Avro, so `None` must become `False` or serialization fails.
    """
    record = dict(transaction)

    event_time = record.get("event_time")
    if isinstance(event_time, datetime):
        if event_time.tzinfo is None:
            event_time = event_time.replace(tzinfo=timezone.utc)
        record["event_time"] = int(event_time.timestamp() * 1000)

    record["is_laundering"] = bool(record.get("is_laundering"))
    return record


def _sender_node(transaction: dict) -> str:
    """
    Partition key = (bank, account), not the account alone.

    Account numbers repeat across banks in this dataset, so keying on the account
    would route two distinct accounts to the same partition and merge their
    per-sender velocity state downstream in Flink.
    """
    return f"{transaction['from_bank']}_{transaction['from_account']}"


def publish_transaction(transaction: dict):
    record = _to_avro(transaction)

    try:
        producer.produce(
            topic=settings.KAFKA_TOPIC,
            key=_sender_node(record),
            value=record,
            headers={
                "trace_id": record["transaction_id"]
            },
            on_delivery=_make_delivery_callback(record)
        )
    except Exception as e:
        # produce() itself can raise synchronously (e.g. BufferError when the
        # local outbound queue is full, or a serialization error) — this path
        # never reaches on_delivery, so it needs its own DLQ write.
        DLQ_ERROR_COUNTER.inc()
        logger.error(f"Kafka produce() failed synchronously: {e}")
        write_to_dlq(topic=settings.KAFKA_TOPIC, error=str(e), transaction=record)
        raise

    producer.poll(0)