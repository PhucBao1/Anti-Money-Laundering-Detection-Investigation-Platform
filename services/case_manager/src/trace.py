"""Record one trace per LLM investigation: a Postgres row plus Prometheus metrics.

Kept in our own database because rejected drafts can quote customer data. Each row stores the
model, prompt version, attempts, latency and rejection reasons.
"""
from __future__ import annotations

import json
import logging
import os
import time

from prometheus_client import Counter, Histogram

from services.case_manager.src.llm import LLM_UNGROUNDED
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
    """Time one investigation and record it, even if it raises.

        with Trace(case_id, model=MODEL) as t:
            ...
            t.record(attempts=2, grounded=True, rejections=[])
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
        if outcome == "ungrounded":
            LLM_UNGROUNDED.inc()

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
            # A failed trace write must not fail the investigation.
            logger.info("trace for %s (not persisted): %s", self.case_id, json.dumps(row))

        return False        # do not suppress an exception from the investigation
