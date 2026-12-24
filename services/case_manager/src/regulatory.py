"""Retrieve published FATF/FinCEN red-flag indicators that match a case.

Typology is an exact filter and cosine similarity ranks within it, so a structuring indicator
is never returned for a pure ring case. The default embedding model is multilingual.
Optional: without pgvector, an embedding server or a corpus, lookups return nothing.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from services.case_manager.src.store import connect

logger = logging.getLogger(__name__)

# Configured separately from semantic.py, which embeds cases rather than this corpus.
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
    """Create the corpus table if pgvector is available; otherwise log a warning."""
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
    """Return the typologies used to filter the corpus: every fired rule, plus CYCLE for a ring.

    The corpus chunker tags passages with the same names.
    """
    typ = {r.get("typology", "").upper() for r in pack.get("rules", []) if r.get("typology")}
    if pack.get("ring"):
        typ.add("CYCLE")
    return sorted(t for t in typ if t)


def _query_text(pack: dict) -> str:
    """Describe the money movement in a few words, as the text to embed for ranking."""
    parts = []
    if pack.get("ring"):
        r = pack["ring"]
        parts.append(f"funds moved through a {r.get('hops','?')}-hop cycle returning to the origin")
    for rule in pack.get("rules", []):
        if rule.get("typology"):
            parts.append(rule["typology"].replace("-", " ").lower())
    return "; ".join(parts) or "suspicious transaction pattern"


def relevant_indicators(pack: dict, limit: int = 4, dsn: str | None = None) -> list[dict]:
    """Return the best-matching indicators, each with its source and pages.

    Returns nothing for a case without a typology, since any match would be generic.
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
    """Return every source name in the corpus."""
    try:
        with connect(dsn) as conn, conn.cursor() as cur:
            cur.execute("SELECT DISTINCT source FROM regulatory_chunks")
            return {r[0] for r in cur.fetchall()}
    except Exception:
        logger.warning("could not read the citation corpus", exc_info=True)
        return set()


def load(chunks_path: Path = DEFAULT_CHUNKS, dsn: str | None = None) -> int:
    """Embed every chunk and upsert it by `chunk_id`. Return the number loaded."""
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
