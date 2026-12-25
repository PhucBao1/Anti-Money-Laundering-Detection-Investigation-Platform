"""Publish transactions to Kafka, reporting success only once the broker has them."""
import asyncio
import logging
import os
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from confluent_kafka import SerializingProducer
from confluent_kafka.serialization import StringSerializer
from confluent_kafka.schema_registry import Schema, SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroSerializer

from services.ingestion_api.src.core.config import settings
from services.ingestion_api.src.core.metrics import (
    KAFKA_STATUS_GAUGE,
    DLQ_ERROR_COUNTER
)
from services.ingestion_api.src.services.dlq_service import write_to_dlq

logger = logging.getLogger(__name__)


producer = None

# For the whole publish. Above the producer's own message.timeout.ms, so its delivery report
# normally arrives first.
PUBLISH_TIMEOUT_S = 20.0

_stop = threading.Event()


class PublishError(RuntimeError):
    """Kafka does not have the transaction. The caller must not report it as accepted."""


def _serve_callbacks(source) -> None:
    """Delivery reports only fire from poll(), and requests now wait for them."""
    while not _stop.is_set():
        source.poll(0.1)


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
                "url": settings.SCHEMA_REGISTRY_URL,
                "timeout": 5,
            }
        )
        # The serializer would do this on the first request, and hang if Kafka is down by then.
        # The client caches the result.
        schema_registry_client.register_schema(
            f"{settings.KAFKA_TOPIC}-value", Schema(schema_str, "AVRO"))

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
            # The default is 5 minutes, during which a misconfigured broker looks like lost data.
            "message.timeout.ms": 15000,
            # No compression.type: Event Hubs rejects compressed Avro batches with
            # UNSUPPORTED_FOR_MESSAGE_FORMAT.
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
        _stop.clear()
        threading.Thread(target=_serve_callbacks, args=(producer,), name="kafka-poll", daemon=True).start()

        KAFKA_STATUS_GAUGE.set(1)
        logger.info("🚀 Kafka Producer started!")

    except Exception as e:
        KAFKA_STATUS_GAUGE.set(0)
        logger.error(f"❌ Kafka init failed, refusing to start: {e}")
        raise

    yield

    _stop.set()
    if producer:
        logger.info("⏳ Flushing Kafka buffer before shutdown...")
        producer.flush(10)
        logger.info("✅ Kafka producer shutdown safely!")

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


async def publish_transaction(transaction: dict) -> None:
    """Produce one transaction and wait for the broker to acknowledge it.

    Raises PublishError if it does not. The transaction is then in the dead-letter file too,
    and a retry by the caller is safe because its id is derived from its content.
    """
    record = _to_avro(transaction)
    loop = asyncio.get_running_loop()
    delivered: asyncio.Future = loop.create_future()

    def settle(err):
        if not delivered.done():
            delivered.set_result(err)

    def on_delivery(err, _msg):
        try:
            loop.call_soon_threadsafe(settle, err)
        except RuntimeError:          # the loop closed first; nobody is waiting any more
            pass

    async def produce_and_wait():
        # In a thread, because the serializer may call the schema registry. Not Starlette's
        # run_in_threadpool: that one finishes the call before a timeout can take effect.
        await asyncio.to_thread(
            producer.produce,
            topic=settings.KAFKA_TOPIC,
            key=_sender_node(record),
            value=record,
            headers={"trace_id": record["transaction_id"]},
            on_delivery=on_delivery,
        )
        return await delivered

    try:
        error = await asyncio.wait_for(produce_and_wait(), PUBLISH_TIMEOUT_S)
    except asyncio.TimeoutError:
        error = f"no delivery report within {PUBLISH_TIMEOUT_S:.0f}s"
    except Exception as exc:          # full local queue, or a serialization error
        error = exc

    if error:
        DLQ_ERROR_COUNTER.inc()
        KAFKA_STATUS_GAUGE.set(0)
        logger.error("publish failed for %s: %s", record["transaction_id"], error)
        write_to_dlq(topic=settings.KAFKA_TOPIC, error=str(error), transaction=record)
        raise PublishError(str(error))
    KAFKA_STATUS_GAUGE.set(1)
