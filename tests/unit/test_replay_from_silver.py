"""
The disaster-recovery path: Iceberg -> Kafka -> Flink rebuilds its state.

Flink never reads Redis or Feast; it only overwrites them. So a lost checkpoint cannot
be repaired by `feast materialize` — the account's next transaction makes an empty
Flink upsert `out_degree = 1` over the true 1,240. The history has to go back through
Kafka, the only thing Flink reads, and Iceberg is what holds it once Kafka's retention
has passed.

Only the pure parts are tested here; the Spark read needs a warehouse.
"""
import importlib.util
import io
import json
from datetime import datetime, timezone
from pathlib import Path

import fastavro
import pytest

from fincrime_core.contracts.avro import TRANSACTION_SCHEMA

REPO = Path(__file__).resolve().parents[2]
MODULE = REPO / "pipelines" / "jobs" / "replay_from_silver.py"

AVRO_SCHEMA = fastavro.parse_schema(
    json.loads(TRANSACTION_SCHEMA.read_text()))


@pytest.fixture(scope="module")
def replay():
    spec = importlib.util.spec_from_file_location("replay_from_silver", MODULE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SILVER_ROW = {
    "transaction_id": "6351ee6e90517f20b5f0f5e78acb91632d02db95",
    "event_time": datetime(2022, 9, 1, 0, 17, tzinfo=timezone.utc),
    "from_bank": "020", "from_account": "800104D70",
    "to_bank": "03196", "to_account": "800107150",
    "amount_paid": 6794.63, "pay_currency": "US Dollar",
    "amount_received": 6794.63, "recv_currency": "US Dollar",
    "payment_format": "reinvestment", "is_laundering": False,
    # Silver carries these; the contract does not.
    "src_node": "020_800104D70", "dst_node": "03196_800107150",
    "processed_at": datetime(2026, 7, 10, tzinfo=timezone.utc),
}


def test_the_replayed_record_matches_the_avro_contract(replay):
    record = replay.to_avro(SILVER_ROW)
    fastavro.schemaless_writer(io.BytesIO(), AVRO_SCHEMA, record)


def test_the_replay_preserves_the_transaction_id(replay):
    """
    The id is what makes a replay safe. deduped_transactions drops the second copy of
    a transaction that is still inside Kafka's retention window, and bronze's upsert
    collapses it. Regenerating ids here would defeat both.
    """
    assert replay.to_avro(SILVER_ROW)["transaction_id"] == SILVER_ROW["transaction_id"]


def test_event_time_is_utc_epoch_millis(replay):
    record = replay.to_avro(SILVER_ROW)
    assert record["event_time"] == int(
        datetime(2022, 9, 1, 0, 17, tzinfo=timezone.utc).timestamp() * 1000)


def test_derived_columns_do_not_leak_into_the_contract(replay):
    # src_node / processed_at exist in silver, not on the wire.
    record = replay.to_avro(SILVER_ROW)
    assert "src_node" not in record
    assert "processed_at" not in record
    assert set(record) == {f["name"] for f in AVRO_SCHEMA["fields"]}


def test_the_replay_is_ordered_by_event_time(replay):
    # account_state is an unbounded sum and order-independent, but the HOP windows are
    # not: a shuffled replay files transactions into the wrong windows.
    source = MODULE.read_text()
    assert 'orderBy("event_time", "transaction_id")' in source


def test_the_replay_streams_rather_than_collecting(replay):
    # collect() would pull months of transactions into the driver heap.
    source = MODULE.read_text()
    assert "toLocalIterator()" in source
    assert ".collect()" not in source
