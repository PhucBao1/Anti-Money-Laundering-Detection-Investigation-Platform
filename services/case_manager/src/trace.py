"""
LLM observability — a structured trace per investigation, without a vendor.

WHY NOT LANGFUSE / PHOENIX
--------------------------
They are good, and they are another hosted (or self-hosted-heavy) service, and — the same reason
the model is self-hosted — an investigation trace carries the evidence: account ids, amounts, the
ring. Shipping that to a third-party observability SaaS is the same cross-border transfer of
customer data the whole self-hosted stack exists to avoid.

So a trace is a row in Postgres and a set of Prometheus counters. Everything a hiring manager wants
to see from "LLM observability" — token cost per case, latency distribution, retry rate, the
grounding-failure rate — is answerable from those two, and none of it leaves the network.

WHAT A TRACE ANSWERS
--------------------
    "why did this case take four seconds"      -> the per-node timings
    "how often does the model invent an account" -> the retry / ungrounded rate
    "what is this costing"                       -> tokens per case x the model's price
    "did the write-up on THIS case get grounded" -> the trace row, kept, auditable

The last one matters most: a compliance write-up that reached a file should be reconstructable —
which model, which prompt version, how many attempts, what it was grounded against. That is not
observability for its own sake; it is the audit trail an LLM in a regulated system has to have.
"""
from __future__ import annotations

import json
import logging
import os
import time

from prometheus_client import Counter, Histogram

from services.case_manager.src.store import connect

logger = logging.getLogger(__name__)

PROMPT_VERSION = os.getenv("LLM_PROMPT_VERSION", "v1")

INVESTIGATIONS = Counter("llm_investigations_total", "Investigations run", ["outcome"])
RETRIES = Histogram("llm_investigation_attempts", "Drafts per investigation",
                    buckets=(1, 2, 3))
INVESTIGATION_LATENCY = Histogram("llm_investigation_seconds", "End-to-end investigation time",
                                  buckets=(1, 2, 5, 10, 30, 60))


DDL = """
CREATE TABLE IF NOT EXISTS llm_traces (
    trace_id      BIGSERIAL PRIMARY KEY,
    case_id       TEXT NOT NULL,
    model         TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    attempts      INT NOT NULL,
    grounded      BOOLEAN NOT NULL,
    -- the failures, quoted, so a rejected write-up is reconstructable: what did the model try to
    -- say that was not in the evidence?
    rejections    JSONB NOT NULL DEFAULT '[]',
    latency_ms    INT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS llm_traces_case ON llm_traces (case_id, created_at DESC);
"""


def init_schema(dsn: str | None = None) -> None:
    try:
        with connect(dsn) as conn, conn.cursor() as cur:
            cur.execute(DDL)
            conn.commit()
    except Exception:
        logger.warning("llm_traces schema unavailable; traces will be logged only", exc_info=True)


class Trace:
    """
    One investigation, timed and recorded. A context manager so the latency is captured even when
    the investigation raises — a crashed investigation is exactly the one you want a trace of.

        with Trace(case_id) as t:
            ... run the agent ...
            t.record(attempts=2, grounded=True, rejections=[...])
    """

    def __init__(self, case_id: str, model: str):
        self.case_id = case_id
        self.model = model
        self.attempts = 0
        self.grounded = False
        self.rejections: list[str] = []
        self._started = 0.0

    def __enter__(self) -> "Trace":
        self._started = time.time()
        return self

    def record(self, attempts: int, grounded: bool, rejections: list[str]) -> None:
        self.attempts = attempts
        self.grounded = grounded
        self.rejections = rejections

    def __exit__(self, exc_type, exc, tb) -> bool:
        latency_ms = int((time.time() - self._started) * 1000)
        INVESTIGATION_LATENCY.observe(latency_ms / 1000)
        if self.attempts:
            RETRIES.observe(min(self.attempts, 3))

        outcome = "error" if exc_type else ("grounded" if self.grounded else "ungrounded")
        INVESTIGATIONS.labels(outcome=outcome).inc()

        # The trace is written whether the investigation succeeded, was rejected, or crashed. A
        # compliance write-up that reached a file must be reconstructable; so must one that did not.
        row = {"case_id": self.case_id, "model": self.model, "prompt_version": PROMPT_VERSION,
               "attempts": self.attempts, "grounded": self.grounded,
               "rejections": self.rejections, "latency_ms": latency_ms}
        try:
            with connect() as conn, conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO llm_traces "
                    "(case_id, model, prompt_version, attempts, grounded, rejections, latency_ms) "
                    "VALUES (%(case_id)s, %(model)s, %(prompt_version)s, %(attempts)s, "
                    "%(grounded)s, %(rejections)s, %(latency_ms)s)",
                    {**row, "rejections": json.dumps(self.rejections)})
                conn.commit()
        except Exception:
            # Never let recording a trace break the investigation it is tracing.
            logger.info("trace for %s (not persisted): %s", self.case_id, json.dumps(row))

        return False        # do not suppress an exception from the investigation
