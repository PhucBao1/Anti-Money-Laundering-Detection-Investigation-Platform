"""Find the passages of published guidance that help answer a question about a case.

The documents are public: FATF and FinCEN lists of warning signs. Only passages filed under the
case's own patterns are considered, then ranked by meaning. Optional: without the documents,
questions are answered from the case alone.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from case_manager import llm
from case_manager.assistant.evidence import CaseFile
from case_manager.assistant.masking import Masker
from case_manager.store import connect

logger = logging.getLogger(__name__)

DEFAULT_CHUNKS = Path(__file__).resolve().parents[4] / "data" / "regulatory" / "chunks.jsonl"
BATCH = 64

# The corpus names patterns differently from the rules.
FILED_UNDER = {"BURST": ["RAPID_MOVEMENT"], "STRUCTURING": ["STRUCTURING", "NEW_ACCOUNT"],
               "LAYERING": ["LAYERING", "RAPID_MOVEMENT", "SHELL_ENTITY"]}

# `embed_model`: vectors of two models cannot be compared, even with the same length.
DDL = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS regulatory_passages (
    embed_model TEXT NOT NULL,
    chunk_id    TEXT NOT NULL,
    source      TEXT NOT NULL,
    page_start  INT,
    page_end    INT,
    typologies  TEXT[] NOT NULL,
    body        TEXT NOT NULL,
    embedding   vector(%(dim)s) NOT NULL,
    PRIMARY KEY (embed_model, chunk_id)
);
CREATE INDEX IF NOT EXISTS regulatory_passages_typologies
    ON regulatory_passages USING gin (typologies);
"""


def init_schema(dsn: str | None = None) -> None:
    """Create the table if pgvector is available; otherwise log a warning."""
    try:
        with connect(dsn) as conn, conn.cursor() as cur:
            cur.execute(DDL % {"dim": llm.EMBED_DIM})
    except Exception:
        logger.warning("pgvector unavailable: answers will not quote guidance", exc_info=True)


def _filed_under(file: CaseFile) -> list[str]:
    shown = {hit.typology for alert in file.alerts for hit in alert.rule_hits}
    shown |= {"CYCLE"} if any(alert.ring for alert in file.alerts) else set()
    return sorted({name for typology in shown for name in FILED_UNDER.get(typology, [typology])})


def relevant(file: CaseFile, question: str, masker: Masker, ledger: llm.Ledger,
             run_id: str | None = None, limit: int = 3, dsn: str | None = None) -> list[dict]:
    """Return the passages closest to the question. Nothing when any part is missing."""
    typologies = _filed_under(file)
    if not typologies:
        return []
    try:
        with connect(dsn) as conn, conn.cursor() as cur:
            cur.execute("SELECT EXISTS (SELECT 1 FROM regulatory_passages WHERE embed_model = %s"
                        " AND typologies && %s)", (llm.EMBED_MODEL, typologies))
            # Do not pay for an embedding there is nothing to compare with.
            if not cur.fetchone()[0]:
                return []
            vector, = llm.embed([masker.mask_free_text(question)], masker, ledger, run_id)
            cur.execute("SELECT source, page_start, page_end, body FROM regulatory_passages"
                        " WHERE embed_model = %s AND typologies && %s"
                        " ORDER BY embedding <=> %s::vector LIMIT %s",
                        (llm.EMBED_MODEL, typologies, vector, limit))
            return [{"source": source, "pages": f"{first}-{last}" if first != last else str(first),
                     "text": body} for source, first, last, body in cur.fetchall()]
    except llm.OverBudget:
        raise
    except Exception:
        logger.warning("guidance lookup failed", exc_info=True)
        return []


def load(chunks_path: Path = DEFAULT_CHUNKS, dsn: str | None = None) -> int:
    """Embed every passage that is not stored yet. Return how many were added."""
    if not chunks_path.exists():
        raise SystemExit(f"no {chunks_path}; run `python -m pipelines.rag.chunk_regulatory`")
    init_schema(dsn)
    # Passages about no pattern in particular are never looked up.
    rows = [row for row in map(json.loads, chunks_path.open()) if row["typologies"] != ["GENERAL"]]
    with connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT chunk_id FROM regulatory_passages WHERE embed_model = %s",
                    (llm.EMBED_MODEL,))
        stored = {row[0] for row in cur.fetchall()}
    missing = [row for row in rows if row["chunk_id"] not in stored]
    ledger = llm.PostgresLedger()
    for start in range(0, len(missing), BATCH):
        batch = missing[start:start + BATCH]
        # Public text, but it still leaves through the same door and its contact addresses go.
        masker = Masker()
        vectors = llm.embed([masker.mask_free_text(row["text"]) for row in batch], masker, ledger)
        with connect(dsn) as conn, conn.cursor() as cur:
            for row, vector in zip(batch, vectors):
                cur.execute("INSERT INTO regulatory_passages (embed_model, chunk_id, source,"
                            " page_start, page_end, typologies, body, embedding)"
                            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                            (llm.EMBED_MODEL, row["chunk_id"], row["source"], row["page_start"],
                             row["page_end"], row["typologies"], row["text"], vector))
    return len(missing)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    from case_manager import store

    store.init_schema()
    print(f"added {load()} passages")


if __name__ == "__main__":
    main()
