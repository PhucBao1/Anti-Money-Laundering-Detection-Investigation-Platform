"""
"What does a supervisor call this, and where is it written down?" — the regulatory-knowledge tier.

WHY THIS EXISTS
---------------
The rest of the case manager can prove things about a transaction: it moved $132,713, it closed an
eleven-hop ring, it fired the SCATTER and GATHER rules. What it cannot do is say *why a regulator
would care* — that a rapid deposit-then-withdraw by a new account is a documented money-laundering
red flag, and which published indicator it matches. That sentence is what turns a score into a
filing an analyst can defend, and it has to come from a real document, not the model's memory.

So this tier retrieves from the chunked FATF/FinCEN corpus (see pipelines/rag/chunk_regulatory.py)
and hands the agent a short list of ACTUAL red-flag indicators, each with its source and page. The
model may cite these; it may not invent others (see the citation guardrail).

TYPOLOGY IS THE EXACT FILTER, SIMILARITY IS THE FUZZY RANK
---------------------------------------------------------
This is the same split the graph tier makes. A case has typologies — CYCLE, SCATTER, STRUCTURING —
and those are an EXACT question: show me only the indicators a supervisor files under these. That is
a `WHERE typologies && ...` overlap, not a vector search. Within that relevant set, WHICH indicator
best matches this specific transaction is a FUZZY question, and that is the cosine rank. Retrieving
a STRUCTURING flag for a pure CYCLE case would be a plausible-looking, wrong citation — exactly what
the typology filter prevents.

MULTILINGUAL BY DESIGN
----------------------
The embedding model defaults to bge-m3, which is cross-lingual: a Vietnamese analyst's case and an
English FATF indicator land near each other in the same space. The generation model (qwen2.5) then
writes the narrative in whatever language is asked while citing the English source verbatim — you do
not translate "FATF Recommendation 20", you cite it.

EVERYTHING HERE DEGRADES TO NOTHING
-----------------------------------
No pgvector, no embedding server, an empty corpus: the case still opens with its score, its rules and
its ring. A regulatory citation makes the write-up more defensible; it is not load-bearing.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from services.case_manager.src.store import connect

logger = logging.getLogger(__name__)

# bge-m3: multilingual, 1024-dim. Its own env vars, independent of the case-similarity embedder in
# semantic.py — that one indexes cases (English evidence), this one indexes a cross-lingual corpus.
EMBED_MODEL = os.getenv("REG_EMBED_MODEL", "bge-m3")
EMBED_DIM = int(os.getenv("REG_EMBED_DIM", "1024"))

DEFAULT_CHUNKS = Path(__file__).resolve().parents[3] / "data" / "regulatory" / "chunks.jsonl"


DDL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS regulatory_chunks (
    chunk_id    TEXT PRIMARY KEY,
    source      TEXT NOT NULL,
    section     TEXT,
    page_start  INT,
    page_end    INT,
    typologies  TEXT[] NOT NULL,
    body        TEXT NOT NULL,
    embedding   vector(%(dim)s) NOT NULL
);

-- The typology filter runs first and is exact; a GIN index makes the array-overlap cheap.
CREATE INDEX IF NOT EXISTS regulatory_typologies ON regulatory_chunks USING gin (typologies);

-- Cosine ANN for the fuzzy rank within the filtered set.
CREATE INDEX IF NOT EXISTS regulatory_ann
    ON regulatory_chunks USING ivfflat (embedding vector_cosine_ops) WITH (lists = 50);
"""


def init_schema(dsn: str | None = None) -> None:
    """Idempotent. Skips cleanly if pgvector is not installed — the platform runs without citations."""
    try:
        with connect(dsn) as conn, conn.cursor() as cur:
            cur.execute(DDL % {"dim": EMBED_DIM})
            conn.commit()
    except Exception:
        logger.warning("pgvector schema unavailable; regulatory retrieval is off", exc_info=True)


def _embed(text: str) -> list[float]:
    from services.case_manager.src.llm import _embed_client as _client

    response = _client().embeddings.create(model=EMBED_MODEL, input=text)
    return response.data[0].embedding


def case_typologies(pack: dict) -> list[str]:
    """
    The typologies this case is filed under — the EXACT filter for retrieval.

    A ring is a CYCLE, whatever else fired. Beyond that, the rule typologies carry over verbatim
    because the chunker tagged the corpus with the same vocabulary the rules speak.
    """
    typ = {r.get("typology", "").upper() for r in pack.get("rules", []) if r.get("typology")}
    if pack.get("ring"):
        typ.add("CYCLE")
    return sorted(t for t in typ if t)


def _query_text(pack: dict) -> str:
    """A short description of the money movement — what we look for a matching indicator TO."""
    parts = []
    if pack.get("ring"):
        r = pack["ring"]
        parts.append(f"funds moved through a {r.get('hops','?')}-hop cycle returning to the origin")
    for rule in pack.get("rules", []):
        if rule.get("typology"):
            parts.append(rule["typology"].replace("-", " ").lower())
    return "; ".join(parts) or "suspicious transaction pattern"


# --------------------------------------------------------------------------------------------------
# Retrieval.
# --------------------------------------------------------------------------------------------------

def relevant_indicators(pack: dict, limit: int = 4, dsn: str | None = None) -> list[dict]:
    """
    The published red-flag indicators most relevant to this case, each with its source and page.

    Typology overlap first (exact), cosine rank second (fuzzy). If the case has no typology — a bare
    REVIEW with nothing fired — there is nothing specific to cite, and we return nothing rather than
    the four nearest generic paragraphs, which would read like padding.
    """
    typ = case_typologies(pack)
    if not typ:
        return []

    try:
        vector = _embed(_query_text(pack))
    except Exception:
        logger.warning("embedding unavailable; no regulatory retrieval", exc_info=True)
        return []

    sql = """
    SELECT chunk_id, source, section, page_start, page_end, typologies, body,
           1 - (embedding <=> %(vec)s::vector) AS similarity
    FROM regulatory_chunks
    WHERE typologies && %(typ)s::text[]          -- exact: only indicators filed under this case's typologies
    ORDER BY embedding <=> %(vec)s::vector        -- fuzzy: nearest within that set
    LIMIT %(limit)s
    """
    try:
        with connect(dsn) as conn, conn.cursor() as cur:
            cur.execute(sql, {"vec": vector, "typ": typ, "limit": limit})
            rows = cur.fetchall()
    except Exception:
        logger.warning("regulatory query failed", exc_info=True)
        return []

    return [
        {"chunk_id": r[0], "source": r[1], "section": r[2],
         "pages": f"{r[3]}-{r[4]}" if r[3] != r[4] else str(r[3]),
         "typologies": r[5], "text": r[6], "similarity": round(float(r[7]), 3)}
        for r in rows
    ]


def citation_corpus(dsn: str | None = None) -> set[str]:
    """
    The set of sources a write-up is ALLOWED to cite — every distinct `source` in the table.

    The citation guardrail uses this the way the grounding guardrail uses the evidence pack: a
    write-up may cite a document that is in the corpus and may not invent "FATF Recommendation 99".
    """
    try:
        with connect(dsn) as conn, conn.cursor() as cur:
            cur.execute("SELECT DISTINCT source FROM regulatory_chunks")
            return {r[0] for r in cur.fetchall()}
    except Exception:
        logger.warning("could not read the citation corpus", exc_info=True)
        return set()


# --------------------------------------------------------------------------------------------------
# Ingestion — run once after chunking, to load the corpus into pgvector.
# --------------------------------------------------------------------------------------------------

def load(chunks_path: Path = DEFAULT_CHUNKS, dsn: str | None = None) -> int:
    """Embed every chunk and upsert it. Idempotent on chunk_id. Returns the number loaded."""
    if not chunks_path.exists():
        logger.error("no chunks at %s — run pipelines.rag.chunk_regulatory first", chunks_path)
        return 0

    init_schema(dsn)
    rows = [json.loads(line) for line in chunks_path.open()]
    loaded = 0
    with connect(dsn) as conn, conn.cursor() as cur:
        for c in rows:
            try:
                vector = _embed(c["text"])
            except Exception:
                logger.warning("embed failed for %s; skipping", c["chunk_id"], exc_info=True)
                continue
            cur.execute(
                "INSERT INTO regulatory_chunks "
                "(chunk_id, source, section, page_start, page_end, typologies, body, embedding) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (chunk_id) DO UPDATE SET embedding = EXCLUDED.embedding, body = EXCLUDED.body",
                (c["chunk_id"], c["source"], c["section"], c["page_start"], c["page_end"],
                 c["typologies"], c["text"], vector))
            loaded += 1
            if loaded % 100 == 0:
                conn.commit()
                logger.info("loaded %d/%d", loaded, len(rows))
        conn.commit()
    logger.info("loaded %d regulatory chunks into pgvector", loaded)
    return loaded


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    load()


if __name__ == "__main__":
    main()
