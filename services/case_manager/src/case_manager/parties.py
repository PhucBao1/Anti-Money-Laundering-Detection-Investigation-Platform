"""Customers and the accounts they own.

    python -m case_manager.parties data/HI-Medium_accounts.csv
"""
from __future__ import annotations

import argparse
import csv
import io
import logging
import re

import psycopg2.extras

from case_manager.store import connect, init_schema

logger = logging.getLogger(__name__)

PROVISIONAL_PREFIX = "account:"


def canonical(account: str) -> str:
    """Drop the leading zeros of the bank code.

    Transfers write bank 20 as "020" and the customer file writes "20". Joined as they are, the
    two never match. Without the zeros every HI-Medium account matches exactly one customer.
    """
    return re.sub(r"^0+(?=\d)", "", account)


def resolve(cur, account: str) -> str:
    """Return the customer who owns the account, creating a provisional one if nobody does."""
    account = canonical(account)
    cur.execute("SELECT party_id FROM party_accounts WHERE account = %s", (account,))
    row = cur.fetchone()
    if row:
        return row[0]
    party_id = PROVISIONAL_PREFIX + account
    cur.execute("INSERT INTO parties (party_id, provisional) VALUES (%s, TRUE)"
                " ON CONFLICT DO NOTHING", (party_id,))
    cur.execute("INSERT INTO party_accounts (account, party_id) VALUES (%s, %s)"
                " ON CONFLICT DO NOTHING", (account, party_id))
    # Read back: the customer file may have been loaded between the two statements.
    cur.execute("SELECT party_id FROM party_accounts WHERE account = %s", (account,))
    return cur.fetchone()[0]


def load(path: str, dsn: str = None) -> dict:
    """Load the bank's customer file. Safe to run again.

    Refuses the whole file if an account has two owners. An account whose provisional customer
    has an open case keeps it until that case is finished; the next load moves it.
    """
    buffer = io.StringIO()
    out = csv.writer(buffer)
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            name = row["Entity Name"]
            out.writerow([canonical(f"{row['Bank ID']}_{row['Account Number']}"),
                          row["Entity ID"], name, name.split("#")[0].strip()])
    buffer.seek(0)

    with connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("CREATE TEMP TABLE incoming (account TEXT, party_id TEXT, name TEXT,"
                    " kind TEXT) ON COMMIT DROP")
        cur.copy_expert("COPY incoming FROM STDIN WITH CSV", buffer)
        cur.execute("SELECT account FROM incoming GROUP BY account"
                    " HAVING count(DISTINCT party_id) > 1 LIMIT 5")
        shared = [row[0] for row in cur.fetchall()]
        if shared:
            raise ValueError(f"accounts with more than one owner, e.g. {shared}")

        cur.execute("INSERT INTO parties (party_id, name, kind)"
                    " SELECT DISTINCT ON (party_id) party_id, name, kind FROM incoming"
                    " ON CONFLICT (party_id) DO UPDATE SET name = EXCLUDED.name,"
                    " kind = EXCLUDED.kind")
        # A provisional customer has one account, so its finished cases follow the account.
        cur.execute(
            """
            CREATE TEMP TABLE moving ON COMMIT DROP AS
                SELECT DISTINCT account, owned.party_id AS old_party, incoming.party_id AS new_party
                  FROM incoming JOIN party_accounts owned USING (account)
                 WHERE owned.party_id <> incoming.party_id
                   AND NOT EXISTS (SELECT 1 FROM cases WHERE cases.party_id = owned.party_id
                                      AND cases.status NOT IN ('filed', 'closed'))
            """)
        cur.execute("UPDATE cases SET party_id = new_party FROM moving JOIN parties"
                    " ON parties.party_id = old_party AND provisional"
                    " WHERE cases.party_id = old_party")
        cur.execute("UPDATE party_accounts SET party_id = new_party FROM moving"
                    " WHERE party_accounts.account = moving.account")
        cur.execute("INSERT INTO party_accounts (account, party_id)"
                    " SELECT DISTINCT account, party_id FROM incoming ON CONFLICT DO NOTHING")
        cur.execute("SELECT count(*) FROM incoming JOIN party_accounts USING (account)"
                    " WHERE incoming.party_id <> party_accounts.party_id")
        waiting = cur.fetchone()[0]
        cur.execute("SELECT count(*), count(DISTINCT party_id) FROM incoming")
        accounts, customers = cur.fetchone()
    return {"accounts": accounts, "customers": customers, "waiting_for_open_cases": waiting}


def profile(party_id: str, dsn: str = None) -> dict | None:
    """Everything the case store knows about a customer: accounts and past cases."""
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT party_id, name, kind, provisional FROM parties WHERE party_id = %s",
                    (party_id,))
        party = cur.fetchone()
        if party is None:
            return None
        cur.execute("SELECT account FROM party_accounts WHERE party_id = %s ORDER BY account",
                    (party_id,))
        accounts = [row["account"] for row in cur.fetchall()]
        cur.execute("SELECT case_id, status, outcome, opened_at, closed_at, assignee,"
                    " previous_case_id FROM cases WHERE party_id = %s ORDER BY opened_at DESC",
                    (party_id,))
        return {**party, "accounts": accounts, "cases": [dict(row) for row in cur.fetchall()]}


def owner_of(account: str, dsn: str = None) -> str | None:
    with connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT party_id FROM party_accounts WHERE account = %s",
                    (canonical(account),))
        row = cur.fetchone()
    return row[0] if row else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path")
    init_schema()
    print(load(parser.parse_args().path))


if __name__ == "__main__":
    main()
