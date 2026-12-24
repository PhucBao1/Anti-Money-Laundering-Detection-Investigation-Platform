"""Find past cases whose evidence resembles this one, using pgvector.

Embeds the deterministic evidence, not the generated narrative, so results do not depend on the
model. Exact account and bank lookups belong in memory.py.
Optional: without pgvector or an embedding server, lookups return nothing.
"""
from __future__ import annotations

import logging
import os

from case_manager.store import connect

logger = logging.getLogger(__name__)

# Must be self-hosted, like the chat model: evidence is customer data.
EMBED_MODEL = os.getenv("LLM_EMBED_MODEL", "nomic-embed-text")
EMBED_DIM = int(os.getenv("LLM_EMBED_DIM", "768"))



DDL = """
-- pgvector, for the fuzzy question only. The exact ones stay on the b-tree indexes.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS alert_vectors (
    alert_id   TEXT PRIMARY KEY REFERENCES alerts(alert_id) ON DELETE CASCADE,
    embedding  vector(%(dim)s) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- IVFFlat for cosine distance. Approximate by design — this is the fuzzy tier, and an approximate
-- nearest neighbour is exactly the right amount of precision for "feels similar".
CREATE INDEX IF NOT EXISTS alert_vectors_ann
    ON alert_vectors USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
"""


def init_schema(dsn: str | None = None) -> None:
    """Create the vector table if pgvector is available; otherwise log a warning."""
    try:
        with connect(dsn) as conn, conn.cursor() as cur:
            cur.execute(DDL % {"dim": EMBED_DIM})
            conn.commit()
    except Exception:
        logger.warning("pgvector schema unavailable; similar-case retrieval is off", exc_info=True)


def render(pack: dict) -> str:
    """Return the evidence as one stable sentence for embedding.

    Amounts are reduced to an order of magnitude and account ids are left out, so cases with
    different accounts can still match.
    """
    import math

    parts = [f"decision {pack.get('decision', '?')}"]

    risk = pack.get("model", {}).get("risk_percentile", 0)
    parts.append(f"risk percentile {'high' if risk >= 0.99 else 'medium' if risk >= 0.9 else 'low'}")

    rules = pack.get("rules", [])
    if rules:
        parts.append("rules " + ", ".join(sorted(r.get("typology", "") for r in rules)))
    else:
        parts.append("no rules fired")

    ring = pack.get("ring")
    if ring:
        parts.append(f"closes a {ring.get('hops', '?')}-hop ring over {ring.get('days_open','?')} days")
        amounts = ring.get("amounts") or [0]
        mag = int(math.log10(max(max(amounts), 1)))
        parts.append(f"ring amounts ~1e{mag}")

    for feat in pack.get("top_features", [])[:3]:
        parts.append(f"driver {feat.get('feature', '')}")

    return "; ".join(parts)


def _embed(text: str) -> list[float]:
    from case_manager.llm import _embed_client as _client

    response = _client().embeddings.create(model=EMBED_MODEL, input=text)
    return response.data[0].embedding


def index(alert_id: str, pack: dict, dsn: str | None = None) -> bool:
    """Embed and store the alert's evidence. Return False on failure instead of raising."""
    try:
        vector = _embed(render(pack))
        with connect(dsn) as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO alert_vectors (alert_id, embedding) VALUES (%s, %s) "
                "ON CONFLICT (alert_id) DO UPDATE SET embedding = EXCLUDED.embedding",
                (alert_id, vector))
            conn.commit()
        return True
    except Exception:
        logger.warning("could not index %s for similarity", alert_id, exc_info=True)
        return False


def similar_cases(pack: dict, limit: int = 5, dsn: str | None = None) -> list[dict]:
    """Return the past cases with the most similar evidence, with their analyst outcomes."""
    try:
        vector = _embed(render(pack))
    except Exception:
        logger.warning("embedding unavailable; no similar-case lookup", exc_info=True)
        return []

    sql = """
    SELECT c.case_id,
           a.decision, c.status, c.outcome,
           1 - (v.embedding <=> %(vec)s::vector) AS similarity
    FROM alert_vectors v
    JOIN alerts a USING (alert_id)
    JOIN cases c USING (case_id)
    WHERE a.alert_id <> %(self)s
    ORDER BY v.embedding <=> %(vec)s::vector      -- cosine distance; smaller is nearer
    LIMIT %(limit)s
    """
    try:
        with connect(dsn) as conn, conn.cursor() as cur:
            cur.execute(sql, {"vec": vector, "self": pack.get("alert_id", ""), "limit": limit})
            rows = cur.fetchall()
    except Exception:
        logger.warning("similarity query failed", exc_info=True)
        return []

    return [
        {"case_id": r[0], "decision": r[1], "status": r[2],
         "analyst_outcome": r[3], "similarity": round(float(r[4]), 3)}
        for r in rows
    ]
