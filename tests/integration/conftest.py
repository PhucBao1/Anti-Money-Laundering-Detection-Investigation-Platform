"""A private Postgres database per test, on the server CASES_DSN names."""
import os
import uuid

import pytest

psycopg2 = pytest.importorskip("psycopg2")


@pytest.fixture
def case_db(monkeypatch):
    """An empty database with the case schema. `CASES_DSN` points at it during the test."""
    server = os.getenv("CASES_DSN")
    if not server:
        pytest.skip("set CASES_DSN to a Postgres server to run this")
    from case_manager import store

    name = f"test_{uuid.uuid4().hex[:12]}"
    admin = psycopg2.connect(server)
    admin.autocommit = True
    with admin.cursor() as cur:
        cur.execute(f"CREATE DATABASE {name}")
    dsn = server.rsplit("/", 1)[0] + f"/{name}"
    monkeypatch.setenv("CASES_DSN", dsn)
    try:
        store.init_schema()
        yield dsn
    finally:
        with admin.cursor() as cur:
            cur.execute(f"DROP DATABASE {name} WITH (FORCE)")
        admin.close()


@pytest.fixture
def sql(case_db):
    """Run one statement and return its rows, if it has any."""
    def run(statement, *parameters):
        with psycopg2.connect(case_db) as conn, conn.cursor() as cur:
            cur.execute(statement, parameters or None)
            return cur.fetchall() if cur.description else None
    return run
