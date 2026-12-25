"""Consume scoring audit events and open a case for each REVIEW or BLOCK decision.

Delivery is at least once: the case id is derived from the transaction id and the insert ignores
duplicates. An offset is committed only once its event is stored or dead-lettered, and a failed
event is read again before anything after it, so no later commit can skip over it.
"""
from __future__ import annotations

import json
import logging
import os
import signal
import time
from datetime import datetime, timezone

import psycopg2
from confluent_kafka import Consumer, KafkaError, Producer, TopicPartition
from pydantic import ValidationError

from fincrime_core.contracts.alert import Alert
from case_manager import regulatory, sampling, semantic, store, trace, workflow
from case_manager.agent import investigate
from case_manager.narrative import evidence_pack


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

KAFKA_BROKERS = os.environ.get("KAFKA_BROKERS", "broker:29092")
AUDIT_TOPIC = os.environ.get("AUDIT_TOPIC", "fraud.decisions.audit")

DLQ_TOPIC = os.environ.get("AUDIT_DLQ_TOPIC", "fraud.decisions.audit.dlq")

# Unexpected errors are retried this often before the event is dead-lettered. A database outage
# is not counted: it says nothing about the event, so it is retried until it ends.
MAX_ATTEMPTS = 5
MAX_BACKOFF_S = 30.0
HOUSEKEEPING_INTERVAL_S = 60.0

# Approvals are audited elsewhere. A few customers a day are sampled from them: sampling.py.
CASE_WORTHY = {"REVIEW", "BLOCK"}

CONSUMER_CONFIG = {
    "bootstrap.servers": KAFKA_BROKERS,
    "group.id": "case-manager",
    # A new deployment must also process the decisions already on the topic.
    "auto.offset.reset": "earliest",
    "enable.auto.commit": False,
}

PRODUCER_CONFIG = {"bootstrap.servers": KAFKA_BROKERS, "acks": "all",
                   "message.timeout.ms": 15000}

if os.environ.get("KAFKA_SECURITY_PROTOCOL", "PLAINTEXT") == "SASL_SSL":
    _SASL = {
        "security.protocol": "SASL_SSL",
        "sasl.mechanism": "PLAIN",
        "sasl.username": "$ConnectionString",
        "sasl.password": os.environ["KAFKA_SASL_PASSWORD"],
    }
    CONSUMER_CONFIG.update(_SASL)
    PRODUCER_CONFIG.update(_SASL)

_running = True


def _shutdown(signum, frame):
    global _running
    logger.info("shutdown signal received, draining")
    _running = False


def enrich_with_ring(event: dict) -> dict | None:
    """Return the ring this transfer closes, or None.

    Runs after the decision because the query is too slow for scoring. A failure is logged and
    the case opens without a ring.
    """
    try:
        from case_manager import graph

        return graph.closes_a_ring(
            sender=event["sender_node"],
            receiver=event["receiver_node"],
            at=event["event_time"])
    except Exception:
        logger.warning("ring check failed for %s; the case opens without it",
                       event.get("transaction_id"), exc_info=True)
        return None


def handle(event: dict) -> bool:
    """Store the event as an alert if it needs work. Return True if one was stored."""
    if event.get("event_type") != "audit":
        return False                      # shadow scores are not decisions
    if event.get("decision") not in CASE_WORTHY:
        _maybe_sample(event)
        return False

    alert = Alert.from_audit_event(event)

    ring = enrich_with_ring(event)
    if ring:
        alert.ring = ring
        logger.info("%s CLOSES A %d-HOP RING opened %d day(s) earlier: %s",
                    alert.alert_id, ring["hops"], ring["days"],
                    " -> ".join(ring["accounts"]))

    # Optional: the case opens whether or not the model produces a write-up.
    if os.getenv("LLM_ENABLED", "false").lower() == "true":
        write_up = _investigate(alert)
        if write_up:
            alert.llm_triage = write_up

    case_id = store.add_alert(alert)
    if case_id is None:
        return False                      # redelivered: already stored and indexed
    logger.info("%s: %s", case_id, alert.summary())

    # Must follow the insert: `alert_vectors` references `alerts`.
    if os.getenv("LLM_ENABLED", "false").lower() == "true":
        semantic.index(alert.alert_id, evidence_pack(alert))
    return True


def _maybe_sample(event: dict) -> None:
    """Offer an approved transfer to the below-threshold sample.

    A bad event is logged, not dead-lettered: an approval creates no obligation to investigate.
    """
    if not sampling.SEED:
        return
    try:
        alert = Alert.from_audit_event(event)
    except ValidationError as exc:
        logger.warning("approval %s left out of the sample: %s", event.get("transaction_id"), exc)
        return
    sampling.consider(alert)


def _investigate(alert: Alert) -> dict | None:
    """Run the agent; an error must not stop the case from opening."""
    try:
        return investigate(alert)
    except Exception:
        logger.warning("investigation unavailable for %s; the case opens without a write-up",
                       alert.alert_id, exc_info=True)
        return None


def dead_letter(producer, msg, error: Exception) -> None:
    """Move an event that cannot become a case aside, and wait until Kafka has it."""
    failures = []
    producer.produce(
        DLQ_TOPIC, value=msg.value(), key=msg.key(),
        headers={"error": f"{type(error).__name__}: {error}"[:1000],
                 "source": f"{msg.topic()}/{msg.partition()}/{msg.offset()}",
                 "failed_at": datetime.now(timezone.utc).isoformat()},
        on_delivery=lambda err, _msg: failures.append(err) if err else None)
    if producer.flush(20) or failures:
        raise RuntimeError(f"dead-letter publish failed: {failures or 'timed out'}")


class EventProcessor:
    """Turn messages into cases without ever committing past one that was not dealt with."""

    def __init__(self, consumer, producer, sleep=time.sleep):
        self.consumer = consumer
        self.producer = producer
        self.sleep = sleep
        self.opened = self.skipped = self.dead = 0
        self._attempts: dict[tuple, int] = {}

    def process(self, msg) -> None:
        position = (msg.topic(), msg.partition(), msg.offset())
        try:
            try:
                created = handle(json.loads(msg.value()))
            except (ValueError, TypeError, KeyError, ValidationError) as exc:
                self._bury(msg, exc)              # retrying cannot fix the content
                created = None
            except (psycopg2.OperationalError, psycopg2.InterfaceError):
                raise
            except Exception as exc:
                if self._attempts.get(position, 0) + 1 < MAX_ATTEMPTS:
                    raise
                self._bury(msg, exc)
                created = None
        except Exception:
            self._retry(msg, position)
            return

        self._attempts.pop(position, None)
        self.consumer.commit(msg)
        if created is not None:
            self.opened += created
            self.skipped += not created

    def _bury(self, msg, error: Exception) -> None:
        dead_letter(self.producer, msg, error)
        self.dead += 1
        logger.error("dead-lettered offset %s: %s", msg.offset(), error)

    def _retry(self, msg, position: tuple) -> None:
        """Rewind to this message, so the next poll returns it and not the one after."""
        attempt = self._attempts[position] = self._attempts.get(position, 0) + 1
        delay = min(2.0 ** (attempt - 1), MAX_BACKOFF_S)
        logger.exception("offset %s failed (attempt %d), retrying in %.0fs",
                         msg.offset(), attempt, delay)
        self.consumer.seek(TopicPartition(*position))
        self.sleep(delay)


class Housekeeping:
    """Work that time triggers instead of an event."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._next = 0.0

    def run_if_due(self) -> None:
        if self._clock() < self._next:
            return
        self._next = self._clock() + HOUSEKEEPING_INTERVAL_S
        for job in (workflow.wake_snoozed, sampling.run_due):
            try:
                job()
            except Exception:
                # Tried again next time. It must not stop alerts from becoming cases.
                logger.exception("%s failed", job.__name__)


def main() -> None:
    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    store.init_schema()
    # Optional schemas for the AI layer. Each one logs a warning if its backend is missing.
    if os.getenv("LLM_ENABLED", "false").lower() == "true":
        semantic.init_schema()
        trace.init_schema()
        regulatory.init_schema()

    consumer = Consumer(CONSUMER_CONFIG)
    consumer.subscribe([AUDIT_TOPIC])
    logger.info("case-manager consuming %s", AUDIT_TOPIC)

    processor = EventProcessor(consumer, Producer(PRODUCER_CONFIG))
    housekeeping = Housekeeping()
    if not sampling.SEED:
        logger.warning("SAMPLE_SEED is not set: no customers are sampled below the threshold")
    try:
        while _running:
            housekeeping.run_if_due()
            msg = consumer.poll(1.0)
            if msg is None:
                continue
            if msg.error():
                if msg.error().code() != KafkaError._PARTITION_EOF:
                    logger.error("kafka error: %s", msg.error())
                continue
            processor.process(msg)
    finally:
        consumer.close()
        logger.info("stopped: %d alerts stored, %d skipped, %d dead-lettered",
                    processor.opened, processor.skipped, processor.dead)


if __name__ == "__main__":
    main()
