"""
Audit and alert events to Kafka.

`flush()` used to be called after every produce. flush() blocks until the broker
acknowledges, so every scoring request paid a full Kafka round-trip on the decision
path — for a message nobody is waiting on. Produce is asynchronous by design:
`poll(0)` services delivery callbacks without blocking, and the buffer is flushed
once, at shutdown.
"""
import atexit
import json
import logging

from confluent_kafka import Producer

from services.model_serving.src.core.config import settings

logger = logging.getLogger(__name__)

_producer_config = {
    "bootstrap.servers": settings.KAFKA_BOOTSTRAP_SERVERS,
    "linger.ms": 10,
    # NOT compression.type (gzip or any codec). Event Hubs' Kafka endpoint rejects any compressed
    # batch that carries the Confluent Avro wire format with UNSUPPORTED_FOR_MESSAGE_FORMAT,
    # confirmed with a real Avro producer run in-network against the live broker. enable.idempotence
    # was the original (wrong) suspect for this error — a controlled run proved idempotent +
    # uncompressed delivers fine, so compression alone is the actual constraint.
    "acks": "all",
    "client.id": "fraud-model-serving",
    # Default is 300000ms — a misconfigured broker connection retries silently for 5 minutes
    # before the on_delivery callback ever fires, which looks exactly like data vanishing.
    "message.timeout.ms": 15000,
}
if settings.KAFKA_SECURITY_PROTOCOL == "SASL_SSL":
    _producer_config.update({
        "security.protocol": "SASL_SSL",
        "sasl.mechanism": "PLAIN",
        "sasl.username": "$ConnectionString",
        "sasl.password": settings.KAFKA_SASL_PASSWORD,
    })

producer = Producer(_producer_config)


def _on_delivery(err, msg):
    if err is not None:
        # The caller returned long ago. The count lives in AUDIT_PUBLISH_FAILURES.
        logger.error("audit delivery failed on %s: %s", msg.topic() if msg else "?", err)


def send_fraud_alert(payload: dict, topic: str = None):
    producer.produce(
        topic or settings.AUDIT_TOPIC,
        json.dumps(payload).encode("utf-8"),
        # Keyed by transaction: a compacted topic then keeps the last decision per
        # transaction, and a replay lands in a deterministic partition.
        key=payload.get("transaction_id"),
        on_delivery=_on_delivery,
    )
    producer.poll(0)


@atexit.register
def _flush_on_shutdown():
    """Do the blocking wait exactly once, when nobody is waiting on a response."""
    remaining = producer.flush(10)
    if remaining:
        logger.error("%d audit events undelivered at shutdown", remaining)
