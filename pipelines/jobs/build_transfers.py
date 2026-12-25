"""Build the local transfer store the investigation API reads when there is no lakehouse.

    python -m pipelines.jobs.build_transfers --source data/gold_parquet --out data/transfers

Same layout as gold.account_edges: each transfer twice, once per endpoint, sorted by account, so a
lookup reads a few row groups. `is_laundering` is left out: it is the dataset's answer.
"""
from __future__ import annotations

import argparse
import logging
import os
import shutil
from pathlib import Path

import duckdb

logger = logging.getLogger(__name__)

# `account_key` has no leading zeros in the bank code, like the customer file.
_ENDPOINT = """
SELECT regexp_replace({node}, '^0+([0-9])', '\\1') AS account_key,
       CAST(row_id AS VARCHAR) AS transaction_id, timestamp AS event_time,
       src_node, dst_node, log_paid, payment_format, pay_currency
  FROM read_parquet('{source}')
"""


def build(source: str, out: str, memory: str = "3GB") -> int:
    """Write the store beside `out`, then swap it in. Return the number of rows."""
    final, staging = Path(out), Path(f"{out}.building")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    files = f"{source}/**/*.parquet"
    con = duckdb.connect()
    con.execute(f"SET memory_limit = '{memory}'")
    con.execute(f"SET temp_directory = '{staging / 'spill'}'")
    con.execute("SET preserve_insertion_order = false")
    # A transfer to oneself is written once.
    con.execute(f"""
        COPY (SELECT * FROM ({_ENDPOINT.format(node='src_node', source=files)}
                             UNION ALL
                             {_ENDPOINT.format(node='dst_node', source=files)}
                              WHERE src_node <> dst_node)
              ORDER BY account_key, event_time)
          TO '{staging / 'transfers.parquet'}'
             (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 100000)""")
    rows = con.execute(f"SELECT count(*) FROM '{staging / 'transfers.parquet'}'").fetchone()[0]
    con.close()
    shutil.rmtree(staging / "spill", ignore_errors=True)
    final.mkdir(parents=True, exist_ok=True)
    # Replacing the file, not the directory, keeps a running container's mount valid.
    os.replace(staging / "transfers.parquet", final / "transfers.parquet")
    staging.rmdir()
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the local transfer store")
    parser.add_argument("--source", default="data/gold_parquet")
    parser.add_argument("--out", default="data/transfers")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logger.info("%d rows -> %s", build(args.source, args.out), args.out)


if __name__ == "__main__":
    main()
