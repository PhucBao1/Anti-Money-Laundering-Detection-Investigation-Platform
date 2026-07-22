"""
Audit events -> investigation cases.

WHAT THIS CONSUMES
------------------
`fraud.decisions.audit`, the topic the scoring service publishes EVERY decision to,
approvals included. Flink already sinks all of it into `gold.fraud_audit` — the immutable
compliance trail, and the reason an approval that later turns out to be laundering stays
replayable.

This consumer reads the same topic for a different purpose: it opens a CASE for the
decisions a human has to look at. Only REVIEW and BLOCK. Opening one for each of the
31.9M approvals would bury the 79 that matter under the 6,626 that do not, which is the
opposite of the job.

AT-LEAST-ONCE, AND WHAT THAT MEANS HERE
---------------------------------------
Kafka redelivers. `case_id` is derived from the transaction id (sha1), so a redelivered
event lands on the case that already exists, and the insert is ON CONFLICT DO NOTHING.
The alternative — upserting the platform's original decision over the row — would
overwrite an analyst's conclusion with the machine's, silently destroying the only new
information this system ever produces.

Offsets are committed only after the write succeeds. A crash re-processes; it does not
drop. Losing an audit event is a hole in a compliance record.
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

# The decisions a human has to work. An APPROVE is audited, not investigated.
CASE_WORTHY = {"REVIEW", "BLOCK"}

CONSUMER_CONFIG = {
    "bootstrap.servers": KAFKA_BROKERS,
    "group.id": "case-manager",
    # A fresh deployment must not skip the decisions already on the topic: those are
    # cases nobody has looked at yet.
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
    """
    Ask the graph the one ring question that is point-in-time valid: does this transfer CLOSE one?

    WHY HERE AND NOT IN THE SCORING PATH
    ------------------------------------
    The query takes about a second and the scoring budget is four milliseconds. It runs here, on
    the ~12,000 transfers the model already flagged, AFTER the payment has been decided — not on
    all 31.9M, and not while a customer waits.

    WHY NOT AS A MODEL FEATURE
    --------------------------
    Because `in_a_ring` is FUTURE information. A ring A->B->C->A closes at t3; at t1, when A pays
    B, the ring does not exist and nobody can know it will. Training on it produces a beautiful
    offline number and a feature serving cannot compute. Only the CLOSING hop is answerable from
    the past — and it is also the transfer most worth stopping.

    A FAILURE HERE MUST NOT LOSE THE CASE. The graph is an enrichment: if Neo4j is down, the case
    still opens with the model's score and the rules' evidence. A compliance record with one field
    missing is a record; a compliance record that was never written is a hole.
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
    """Returns True if a new case was opened."""
    if event.get("event_type") != "audit":
        return False                      # shadow scores are not decisions
    if event.get("decision") not in CASE_WORTHY:
        return False

    case = Case.from_audit_event(event)

    ring = enrich_with_ring(event)
    if ring:
        # The one piece of evidence the model could not have produced. "0.94" is not something a
        # compliance officer can file; "$132,713 left this account, walked eleven others across
        # five days, and came back" is.
        case.ring = ring
        logger.info("%s CLOSES A %d-HOP RING opened %d day(s) earlier: %s",
                    case.case_id, ring["hops"], ring["days"],
                    " -> ".join(ring["accounts"]))

    # The write-up — from a self-hosted model, over evidence the platform can prove, and discarded
    # if it invents. NONE of it is load-bearing: the case opens with its score, its rules and its
    # ring whether or not the model is up, grounded, or even installed. See services/.../agent.py.
    if os.getenv("LLM_ENABLED", "false").lower() == "true":
        write_up = _investigate(case)
        if write_up:
            case.llm_triage = write_up

    created = store.upsert(case)
    if created:
        logger.info("opened %s", case.summary())

        # AFTER the upsert, not before: case_vectors.case_id has a foreign key on cases.case_id,
        # so indexing a case that is not durably written yet fails the constraint every time. Only
        # worth doing for a case this call actually created — a redelivery of one already indexed
        # would just re-embed the same evidence for no benefit.
        if os.getenv("LLM_ENABLED", "false").lower() == "true":
            semantic.index(case.case_id, evidence_pack(case))

    return created


def _investigate(case: Case) -> dict | None:
    """Isolated so a broken import (langgraph, openai) cannot stop cases from opening."""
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
    # The two optional schemas: pgvector for similar-case retrieval, and the LLM trace table. Both
    # init idempotently and skip cleanly if their backend is absent — the case store works without
    # either, and the platform runs whether or not the AI layer is enabled.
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
                # One malformed event must not stall the case queue. It is still in the
                # audit trail; it simply never becomes a case.
                logger.error("undecodable audit event at offset %s", msg.offset())
                consumer.commit(msg)
                continue

            try:
                if handle(event):
                    opened += 1
                else:
                    skipped += 1
            except Exception:
                # Do NOT commit: an audit event we failed to store is a case that would
                # never be investigated. Re-process it.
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