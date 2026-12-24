"""Publish audit events to Kafka without making the caller wait for the broker.

Each event goes to the local outbox first. A background thread serves delivery callbacks and
resends whatever the broker has not acknowledged, including events left by a previous process.
"""
import atexit
import json
import logging
import threading

from confluent_kafka import Producer

from services.model_serving.src.core.config import settings
from services.model_serving.src.core.metrics import AUDIT_OUTBOX_PENDING
from services.model_serving.src.services.audit_outbox import AuditOutbox

logger = logging.getLogger(__name__)

MESSAGE_TIMEOUT_S = 15
# Longer than the producer's own timeout, so an event still in flight is not sent twice.
RESEND_AFTER_S = 2 * MESSAGE_TIMEOUT_S

_producer_config = {
    "bootstrap.servers": settings.KAFKA_BOOTSTRAP_SERVERS,
    "linger.ms": 10,
    # No compression.type: Event Hubs rejects compressed batches with
    # UNSUPPORTED_FOR_MESSAGE_FORMAT.
    "acks": "all",
    "client.id": "fraud-model-serving",
    # The default is 5 minutes, during which a misconfigured broker looks like lost data.
    "message.timeout.ms": MESSAGE_TIMEOUT_S * 1000,
}
if settings.KAFKA_SECURITY_PROTOCOL == "SASL_SSL":
    _producer_config.update({
        "security.protocol": "SASL_SSL",
        "sasl.mechanism": "PLAIN",
        "sasl.username": "$ConnectionString",
        "sasl.password": settings.KAFKA_SASL_PASSWORD,
    })

producer = Producer(_producer_config)

_outbox: AuditOutbox | None = None
_outbox_lock = threading.Lock()
_stop = threading.Event()
_thread: threading.Thread | None = None


def outbox() -> AuditOutbox:
    global _outbox
    with _outbox_lock:
        if _outbox is None:
            _outbox = AuditOutbox(settings.AUDIT_OUTBOX_PATH)
        return _outbox


def _produce(payload: dict, row_id: int | None) -> None:
    def on_delivery(err, msg):
        if err is not None:
            logger.error("audit delivery failed for %s, will resend: %s",
                         payload.get("transaction_id"), err)
        elif row_id is not None:
            outbox().acknowledge(row_id)

    producer.produce(
        settings.AUDIT_TOPIC,
        json.dumps(payload).encode("utf-8"),
        # Keyed by transaction, so a replay lands in the same partition.
        key=payload.get("transaction_id"),
        on_delivery=on_delivery,
    )


def send_fraud_alert(payload: dict) -> None:
    """Journal the event, then hand it to Kafka. Raise only if both fail."""
    row_id = None
    try:
        row_id = outbox().add(payload)
    except Exception:
        logger.exception("audit outbox unavailable; relying on Kafka alone")

    try:
        _produce(payload, row_id)
    except Exception:
        # A full local queue. The journalled copy is resent once the queue drains.
        if row_id is None:
            raise
        logger.warning("audit event %s queued for resend", payload.get("transaction_id"))
    producer.poll(0)


def resend_unacknowledged(older_than: float = RESEND_AFTER_S) -> int:
    """Produce every journalled event the broker has not confirmed. Return how many."""
    claimed = outbox().claim_unacknowledged(older_than)
    for sent, (row_id, payload) in enumerate(claimed):
        try:
            _produce(payload, row_id)
        except BufferError:
            return sent
    return len(claimed)


def _run() -> None:
    while not _stop.is_set():
        try:
            producer.poll(0.5)
            resent = resend_unacknowledged()
            if resent:
                logger.info("resent %d audit events", resent)
            AUDIT_OUTBOX_PENDING.set(outbox().pending())
        except Exception:
            logger.exception("audit resend failed; retrying")
        _stop.wait(1.0)


def start() -> None:
    """Start the delivery thread. Called once per worker process."""
    global _thread
    if _thread is None or not _thread.is_alive():
        _stop.clear()
        _thread = threading.Thread(target=_run, name="audit-delivery", daemon=True)
        _thread.start()


@atexit.register
def stop() -> None:
    _stop.set()
    if _thread is not None:
        _thread.join(timeout=3)
    remaining = producer.flush(10)
    if remaining:
        logger.warning("%d audit events unacknowledged; they stay in the outbox", remaining)
