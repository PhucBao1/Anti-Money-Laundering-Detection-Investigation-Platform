"""
"Have we seen something LIKE this?" — the one memory question that is genuinely fuzzy.

WHERE THE LINE IS
-----------------
Memory answers three questions, and only ONE of them is semantic:

    this ACCOUNT, in another case        -> equality on an indexed column (memory.related_cases)
    this COUNTERPARTY BANK, across cases -> a GROUP BY                    (memory.related_cases)
    a case that FEELS like this one      -> vector similarity            <- HERE

The first two are exact, and answering them with a vector search would be slower and approximate.
This module is for the third: a mule that scatters across thirty banks and closes a ring looks like
another mule that scatters across thirty banks and closes a ring, even though every account id is
different. That resemblance is not a WHERE clause — it is a distance in an embedding space.

WHAT IS EMBEDDED, AND WHY NOT THE NARRATIVE
-------------------------------------------
A DETERMINISTIC rendering of the EVIDENCE, not the LLM's narrative. The narrative is generated,
sometimes discarded (when the model invents), and would make the retrieval index depend on the
model's mood. The evidence — typology, which rules fired, whether a ring closed, the amount bucket
— is a fact, and two cases with the same facts should retrieve each other whether or not either has
a write-up yet.

WHY THIS IS GraphRAG DONE HONESTLY
----------------------------------
The exact question ("does this transfer close a ring") is a Cypher traversal — precise, not fuzzy,
and answered in the graph layer. The fuzzy question ("what does this resemble") is a vector search.
Using vector similarity for the exact question would approximate an answer that was exact; using it
for the fuzzy one is what it is for. Both feed the same grounded LLM. That is retrieval-augmented
generation over a graph, with each retrieval using the tool that fits its question.

EVERYTHING HERE DEGRADES TO NOTHING
-----------------------------------
No pgvector extension, no embedding server, a failed query: the case still opens with its score,
its rules and its ring. Similar-case retrieval makes an analyst faster; it is not load-bearing, and
a compliance platform that stops working when a similarity search does is not a compliance platform.
"""
from __future__ import annotations

import logging
import os

from services.case_manager.src.store import connect

logger = logging.getLogger(__name__)

# nomic-embed-text via the same self-hosted OpenAI-compatible endpoint the write-up uses. The data
# never leaves the network — an evidence pack is customer data, and a hosted embedding API is a
# cross-border transfer of it just as much as a hosted chat API is.
EMBED_MODEL = os.getenv("LLM_EMBED_MODEL", "nomic-embed-text")
EMBED_DIM = int(os.getenv("LLM_EMBED_DIM", "768"))

# The cases Postgres must run the `pgvector/pgvector:pg16` image (or have the extension installed)
# for this tier to work. If it does not, init_schema below skips cleanly and the platform runs
# without similar-case retrieval — the exact tier (memory.py) does not need it.


DDL = """
-- pgvector, for the fuzzy question only. The exact ones stay on the b-tree indexes.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS case_vectors (
    case_id    TEXT PRIMARY KEY REFERENCES cases(case_id) ON DELETE CASCADE,
    embedding  vector(%(dim)s) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- IVFFlat for cosine distance. Approximate by design — this is the fuzzy tier, and an approximate
-- nearest neighbour is exactly the right amount of precision for "feels similar".
CREATE INDEX IF NOT EXISTS case_vectors_ann
    ON case_vectors USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
"""


def init_schema(dsn: str | None = None) -> None:
    """Idempotent. Skips cleanly if pgvector is not installed — the platform runs without it."""
    try:
        with connect(dsn) as conn, conn.cursor() as cur:
            cur.execute(DDL % {"dim": EMBED_DIM})
            conn.commit()
    except Exception:
        logger.warning("pgvector schema unavailable; similar-case retrieval is off", exc_info=True)


def render(pack: dict) -> str:
    """
    The evidence, as a stable sentence — the thing that gets embedded.

    Deterministic and FACT-ONLY. Amounts are bucketed to orders of magnitude, because "a ~100k
    transfer" and "a ~120k transfer" should embed close, and the exact figure is noise for
    similarity. Account ids are deliberately EXCLUDED: the point of this tier is to find cases that
    resemble each other DESPITE different accounts.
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
    from services.case_manager.src.llm import _embed_client as _client

    response = _client().embeddings.create(model=EMBED_MODEL, input=text)
    return response.data[0].embedding


def index(case_id: str, pack: dict, dsn: str | None = None) -> bool:
    """Embed a case's evidence and store it. Best-effort — a failure loses a retrieval, not a case."""
    try:
        vector = _embed(render(pack))
        with connect(dsn) as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO case_vectors (case_id, embedding) VALUES (%s, %s) "
                "ON CONFLICT (case_id) DO UPDATE SET embedding = EXCLUDED.embedding",
                (case_id, vector))
            conn.commit()
        return True
    except Exception:
        logger.warning("could not index %s for similarity", case_id, exc_info=True)
        return False


def similar_cases(pack: dict, limit: int = 5, dsn: str | None = None) -> list[dict]:
    """
    The k cases whose EVIDENCE most resembles this one — with what the analyst concluded on each.

    A resemblance is a lead, not a verdict. "Three cases that looked like this were confirmed
    laundering" is worth putting in front of an analyst; "and two were false positives" is worth
    just as much, and stops a third analyst re-deriving the same dismissal.
    """
    try:
        vector = _embed(render(pack))
    except Exception:
        logger.warning("embedding unavailable; no similar-case lookup", exc_info=True)
        return []

    sql = """
    SELECT v.case_id,
           c.decision, c.status, c.outcome,
           1 - (v.embedding <=> %(vec)s::vector) AS similarity
    FROM case_vectors v
    JOIN cases c ON c.case_id = v.case_id
    WHERE c.case_id <> %(self)s
    ORDER BY v.embedding <=> %(vec)s::vector      -- cosine distance; smaller is nearer
    LIMIT %(limit)s
    """
    try:
        with connect(dsn) as conn, conn.cursor() as cur:
            cur.execute(sql, {"vec": vector, "self": pack.get("case_id", ""), "limit": limit})
            rows = cur.fetchall()
    except Exception:
        logger.warning("similarity query failed", exc_info=True)
        return []

    return [
        {"case_id": r[0], "decision": r[1], "status": r[2],
         "analyst_outcome": r[3], "similarity": round(float(r[4]), 3)}
        for r in rows
    ]
