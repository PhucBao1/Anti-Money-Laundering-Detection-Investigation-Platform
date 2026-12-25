"""Build the history that rule changes are replayed on.

    python -m pipelines.jobs.build_rule_history --out data/rule_history

One row per transfer: what the rules look at, and what the transfer turned out to be. The second
half is the dataset's answer, standing in for the outcomes a bank would have on file. Only the
simulation reads this file; no investigator's screen does.
"""
from __future__ import annotations

import argparse
import csv
import logging
import os
from pathlib import Path

import duckdb

from fincrime_core.rules import FIELDS

logger = logging.getLogger(__name__)


def planted_chains(path: str) -> list[tuple]:
    """Return (chain, typology, time, from, to, amount) for each transfer of a planted scheme."""
    rows, chain, typology = [], 0, None
    with open(path, newline="") as fh:
        for line in csv.reader(fh):
            if not line:
                continue
            if line[0].startswith("BEGIN LAUNDERING ATTEMPT"):
                chain, typology = chain + 1, line[0].split(" - ")[1].split(":")[0].strip()
            elif not line[0].startswith("END"):
                when, from_bank, sender, to_bank, receiver, _, _, paid = line[:8]
                rows.append((chain, typology, when.replace("/", "-"), f"{from_bank}_{sender}",
                             f"{to_bank}_{receiver}", float(paid)))
    return rows


def build(source: str, patterns: str, out: str, memory: str = "3GB") -> dict:
    final, staging = Path(out) / "history.parquet", Path(out) / "building.parquet"
    final.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"SET memory_limit = '{memory}'; SET preserve_insertion_order = false")
    con.execute("CREATE TABLE planted (chain INTEGER, typology VARCHAR, paid_at TIMESTAMP,"
                " src VARCHAR, dst VARCHAR, paid DOUBLE)")
    con.executemany("INSERT INTO planted VALUES (?, ?, ?, ?, ?, ?)", planted_chains(patterns))
    transfers = f"read_parquet('{source}/*.parquet')"
    # Two planted transfers can look alike; each transfer still belongs to one chain.
    con.execute(f"""
        CREATE TABLE matched AS
        SELECT row_id, min(chain) AS chain, min_by(typology, chain) AS typology
          FROM {transfers} g JOIN planted p
            ON p.paid_at = g.timestamp AND p.src = g.src_node AND p.dst = g.dst_node
           AND abs(ln(1 + p.paid) - g.log_paid) < 0.0001
         WHERE g.is_laundering GROUP BY row_id""")
    fields = ", ".join("exp(g.log_paid) - 1 AS amount_paid" if name == "amount_paid"
                       else f"g.{name}" for name in FIELDS)
    con.execute(f"""
        COPY (SELECT CAST(g.timestamp AS DATE) AS day,
                     CAST(hash(g.src_node) % 2147483647 AS INTEGER) AS sender, {fields},
                     g.is_laundering AS laundering, m.chain, m.typology
                FROM {transfers} g LEFT JOIN matched m USING (row_id))
          TO '{staging}' (FORMAT parquet, COMPRESSION zstd)""")
    rows, found = con.execute(
        f"SELECT count(*), count(DISTINCT chain) FROM '{staging}'").fetchone()
    planted, = con.execute("SELECT count(DISTINCT chain) FROM planted").fetchone()
    con.close()
    os.replace(staging, final)
    return {"transfers": rows, "chains": found, "planted": planted}


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the history rule changes are replayed on")
    parser.add_argument("--source", default="data/gold_parquet")
    parser.add_argument("--patterns", default="data/HI-Medium_Patterns.txt")
    parser.add_argument("--out", default="data/rule_history")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logger.info("%s", build(args.source, args.patterns, args.out))


if __name__ == "__main__":
    main()
