"""A few made-up transfers to replay rule changes on, where nobody has built the real history.

    python -m tests.e2e.rule_history add
    python -m tests.e2e.rule_history remove
"""
import sys
from pathlib import Path

import duckdb

HISTORY = Path("data/rule_history/history.parquet")
# Marks the file as made up, so that `remove` never deletes a real one.
MADE_UP = HISTORY.with_name("made_up")


def add() -> None:
    if HISTORY.exists():
        return
    MADE_UP.touch()
    duckdb.execute(f"""COPY (
        SELECT DATE '2022-09-01' AS day, i AS sender, 1 AS src_outdeg, 0 AS self_loop,
               1 AS same_currency, i AS distinct_receivers_1h, 0 AS distinct_senders_1h,
               i AS tx_count_1h, 0.0 AS cross_bank_ratio_1h, 0.0 AS total_amount_1h,
               5.0 AS amount_paid, i % 2 = 0 AS laundering,
               CASE WHEN i % 2 = 0 THEN i END AS chain, 'STACK' AS typology
          FROM range(50) t(i)) TO '{HISTORY}' (FORMAT parquet)""")


def remove() -> None:
    if MADE_UP.exists():
        HISTORY.unlink(missing_ok=True)
        MADE_UP.unlink()


if __name__ == "__main__":
    {"add": add, "remove": remove}[sys.argv[1]]()
