"""
The money-flow graph, into a store that can walk it.

WHY BULK IMPORT AND NOT `CREATE` STATEMENTS
-------------------------------------------
31.9M relationships. Written one Cypher statement at a time — even batched, even with UNWIND —
that is hours, because every write goes through the transaction log and the index. Neo4j's
offline bulk importer builds the store files directly and does 31.9M relationships in minutes.
The price is that the database must be STOPPED while it runs, which is the right trade for a
nightly rebuild and the wrong one for anything else.

WHY THE EDGE LIST COMES FROM gold.account_edges
-----------------------------------------------
It is already bucketed and sorted by node, so reading it is a scan of files that are laid out
the way the graph wants them. And it is the same table the investigation API reads, which means
the graph and the lakehouse cannot disagree about what a transfer is — a class of bug this
repository has paid for three times.

Only the `out` direction is loaded. account_edges stores each transfer twice, once per endpoint,
because a SQL predicate can only filter one column; a graph does not need that — a relationship
is traversable from both ends by construction. Loading both would double the edges and turn
every path query into a walk that can go backwards along the money.
"""
from __future__ import annotations

import argparse
import csv
import os
import subprocess
import time
from pathlib import Path


# Where the neo4j container looks for import files (the `neo4j-import` volume).
IMPORT_DIR = Path(os.getenv("NEO4J_IMPORT_DIR", "/var/lib/neo4j/import"))
CONTAINER = os.getenv("NEO4J_CONTAINER", "fraud-neo4j")


def _table():
    from pyiceberg.catalog.sql import SqlCatalog

    catalog = SqlCatalog("lakehouse", **{
        "uri": os.getenv("ICEBERG_PY_URI",
                         "postgresql+psycopg2://admin:password@localhost:5432/iceberg_metadata"),
        "warehouse": os.getenv("ICEBERG_WAREHOUSE", "s3a://warehouse/"),
        "s3.endpoint": os.getenv("S3_ENDPOINT_HOST", "http://localhost:9000"),
        "s3.access-key-id": os.getenv("AWS_ACCESS_KEY_ID", "admin"),
        "s3.secret-access-key": os.getenv("AWS_SECRET_ACCESS_KEY", "password"),
        "s3.region": os.getenv("AWS_REGION", "us-east-1"),
        "s3.connect-timeout": "60", "s3.request-timeout": "600",
    })
    return catalog.load_table(("gold", "account_edges"))


def export_csv(out_dir: Path, limit: int | None = None) -> tuple[int, int]:
    """
    gold.account_edges -> the two CSVs neo4j-admin wants.

    Read straight from Iceberg, in batches. The node file must be DEDUPLICATED and the edge file
    must not be, so the accounts are collected in a set as the edges stream past — one pass, and
    the only thing held in memory is the account ids (2.07M strings, about 200 MB).
    """
    import numpy as np

    out_dir.mkdir(parents=True, exist_ok=True)
    accounts: set[str] = set()
    edges = 0

    # ONE DIRECTION. account_edges stores every transfer twice, once per endpoint, because a SQL
    # predicate can only filter one column. A graph does not need that — a relationship is
    # traversable from both ends by construction — and loading both would double the edges and
    # let every path query walk backwards along the money.
    scan = _table().scan(
        row_filter="direction = 'out'",
        selected_fields=("node", "counterparty", "log_paid", "event_time",
                         "transaction_id", "is_laundering"))

    with open(out_dir / "edges.csv", "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow([":START_ID(Account)", ":END_ID(Account)", ":TYPE",
                         "amount:double", "at:datetime", "tx_id", "laundering:boolean"])

        for batch in scan.to_arrow_batch_reader():
            frame = batch.to_pandas()
            # Gold stores log_paid; the graph wants dollars, because "how much came back" is the
            # question a ring is ranked by. log1p and expm1 are exact inverses.
            amounts = np.expm1(frame["log_paid"].to_numpy(dtype="float64"))

            for node, counterparty, amount, when, tid, bad in zip(
                    frame["node"], frame["counterparty"], amounts,
                    frame["event_time"], frame["transaction_id"], frame["is_laundering"]):
                accounts.add(node)
                accounts.add(counterparty)
                writer.writerow([node, counterparty, "PAID", f"{amount:.2f}",
                                 when.isoformat(), tid, "true" if bad else "false"])
                edges += 1

            del frame
            if limit and edges >= limit:
                break

    with open(out_dir / "accounts.csv", "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["accountId:ID(Account)", "bank", ":LABEL"])
        for account in accounts:
            # "bank_account" — the bank is the prefix, and it is what makes "how many
            # INSTITUTIONS does this ring touch" a question you can ask.
            writer.writerow([account, account.split("_", 1)[0], "Account"])

    return len(accounts), edges


def bulk_import(database: str = "neo4j") -> None:
    """
    neo4j-admin database import full — builds the store files directly.

    The database must be STOPPED. That is not a limitation to work around, it is the reason this
    is fast: nothing goes through the transaction log, nothing updates an index incrementally.
    """
    print("\nstopping neo4j (the bulk importer writes the store files directly)...")
    subprocess.run(["docker", "exec", CONTAINER, "neo4j", "stop"], check=False)
    time.sleep(5)

    command = [
        "docker", "exec", CONTAINER,
        "neo4j-admin", "database", "import", "full",
        "--overwrite-destination",
        f"--nodes=Account={IMPORT_DIR}/accounts.csv",
        f"--relationships=PAID={IMPORT_DIR}/edges.csv",
        "--skip-bad-relationships",     # an edge to an account the node file missed
        "--skip-duplicate-nodes",
        database,
    ]
    print(" ".join(command[2:]))
    subprocess.run(command, check=True)

    print("\nstarting neo4j...")
    subprocess.run(["docker", "restart", CONTAINER], check=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Load the money-flow graph into Neo4j")
    ap.add_argument("--staging", default="data/neo4j_import",
                    help="where the CSVs are written; mount this into the container's import dir")
    ap.add_argument("--limit", type=int, default=None,
                    help="stop after N edges — a smoke test, not a run")
    ap.add_argument("--csv-only", action="store_true",
                    help="write the CSVs and stop, without touching the database")
    args = ap.parse_args()

    started = time.time()
    nodes, edges = export_csv(Path(args.staging), args.limit)
    print(f"{nodes:,} accounts, {edges:,} transfers  ->  {args.staging}  "
          f"({time.time() - started:.0f}s)")

    if args.csv_only:
        print("\n--csv-only: nothing was loaded. Copy the CSVs into the container's import "
              "volume and run the bulk import when you are ready.")
        return

    bulk_import()
    print(f"\ndone in {time.time() - started:.0f}s")


if __name__ == "__main__":
    main()
