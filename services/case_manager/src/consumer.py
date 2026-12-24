"""Consume scoring audit events and open a case for each REVIEW or BLOCK decision.

Delivery is at least once: the case id is derived from the transaction id and the insert ignores
duplicates. Each offset is committed after its event has been handled.
"""
from __future__ import annotations

import json
import logging
import os
import signal

from confluent_kafka import Consumer, KafkaError

from libs.schemas.pydantic_models.case import Case
from services.case_manager.src import store
from services.case_manager.src import regulatory, semantic, trace
from services.case_manager.src.agent import investigate
from services.case_manager.src.narrative import evidence_pack


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

KAFKA_BROKERS = os.environ.get("KAFKA_BROKERS", "broker:29092")
AUDIT_TOPIC = os.environ.get("AUDIT_TOPIC", "fraud.decisions.audit")

# Approvals are audited elsewhere and never open a case.
CASE_WORTHY = {"REVIEW", "BLOCK"}

CONSUMER_CONFIG = {
    "bootstrap.servers": KAFKA_BROKERS,
    "group.id": "case-manager",
    # A new deployment must also process the decisions already on the topic.
    "auto.offset.reset": "earliest",
    "enable.auto.commit": False,
}

if os.environ.get("KAFKA_SECURITY_PROTOCOL", "PLAINTEXT") == "SASL_SSL":
    CONSUMER_CONFIG.update({
        "security.protocol": "SASL_SSL",
        "sasl.mechanism": "PLAIN",
        "sasl.username": "$ConnectionString",
        "sasl.password": os.environ["KAFKA_SASL_PASSWORD"],
    })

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
        from services.case_manager.src import graph

        return graph.closes_a_ring(
            sender=event["sender_node"],
            receiver=event["receiver_node"],
            at=event["timestamp"])
    except Exception:
        logger.warning("ring check failed for %s; the case opens without it",
                       event.get("transaction_id"), exc_info=True)
        return None


def handle(event: dict) -> bool:
    """Open a case for the event if it needs one. Return True if a case was created."""
    if event.get("event_type") != "audit":
        return False                      # shadow scores are not decisions
    if event.get("decision") not in CASE_WORTHY:
        return False

    case = Case.from_audit_event(event)

    ring = enrich_with_ring(event)
    if ring:
        case.ring = ring
        logger.info("%s CLOSES A %d-HOP RING opened %d day(s) earlier: %s",
                    case.case_id, ring["hops"], ring["days"],
                    " -> ".join(ring["accounts"]))

    # Optional: the case opens whether or not the model produces a write-up.
    if os.getenv("LLM_ENABLED", "false").lower() == "true":
        write_up = _investigate(case)
        if write_up:
            case.llm_triage = write_up

    created = store.upsert(case)
    if created:
        logger.info("opened %s", case.summary())

        # Must follow the upsert: `case_vectors.case_id` references `cases.case_id`. Redelivered
        # events are skipped because they are already indexed.
        if os.getenv("LLM_ENABLED", "false").lower() == "true":
            semantic.index(case.case_id, evidence_pack(case))

    return created


def _investigate(case: Case) -> dict | None:
    """Run the agent; an error must not stop the case from opening."""
    try:

        return investigate(case)
    except Exception:
        logger.warning("investigation unavailable for %s; the case opens without a write-up",
                       case.case_id, exc_info=True)
        return None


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

    opened = skipped = 0
    try:
        while _running:
            msg = consumer.poll(1.0)
            if msg is None:
                continue
            if msg.error():
                if msg.error().code() != KafkaError._PARTITION_EOF:
                    logger.error("kafka error: %s", msg.error())
                continue

            try:
                event = json.loads(msg.value())
            except (ValueError, TypeError):
                # Malformed events must not block the queue. They stay on the audit topic.
                logger.error("undecodable audit event at offset %s", msg.offset())
                consumer.commit(msg)
                continue

            try:
                if handle(event):
                    opened += 1
                else:
                    skipped += 1
            except Exception:
                # Do not commit: this event has not been stored.
                logger.exception("failed to open a case for %s",
                                 event.get("transaction_id"))
                continue

            consumer.commit(msg)
            if (opened + skipped) % 500 == 0:
                logger.info("%d cases opened, %d approvals skipped", opened, skipped)
    finally:
        consumer.close()
        logger.info("stopped: %d cases opened, %d skipped", opened, skipped)


if __name__ == "__main__":
    main()