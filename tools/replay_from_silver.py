"""
Replay history out of Iceberg back onto Kafka, so Flink can rebuild its state.

WHY THIS EXISTS
Flink's account totals live in RocksDB, checkpointed to durable storage. A crash is
harmless: state and Kafka offsets rewind together. Losing the checkpoints is not.
The job then restarts empty and recomputes from the topic — which only works as far
back as retention reaches.

And Flink cannot be rescued from the other side. It never reads Redis or Feast; it
only overwrites them. Rebuilding Redis from `feast materialize` buys nothing: the
account's next transaction makes an empty Flink upsert `out_degree = 1` over the true
1,240. So the history has to go back through Kafka, which is the only thing Flink
reads.

Iceberg holds what Kafka has forgotten:

    silver.transactions   ████████████████████████░          (months, no expiry)
    transactions.raw                        ░████████████    (14 days)
                                            ↑ they overlap

Replaying the overlap is free — the deterministic transaction_id makes it a no-op.
`views/deduped_transactions.sql` drops the second copy, and bronze's upsert collapses
it. That is exactly the property the dedup exists for.

    python tools/replay_from_silver.py --since 2022-09-01 --tps 5000

RUN IT WITH FLINK STOPPED, then start Flink from an empty state with
`scan.startup.mode = earliest-offset`. Replaying into a running job just adds
duplicates for the dedup to drop; it does not rebuild anything.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from confluent_kafka import SerializingProducer  # noqa: E402
from confluent_kafka.schema_registry import SchemaRegistryClient  # noqa: E402
from confluent_kafka.schema_registry.avro import AvroSerializer  # noqa: E402
from confluent_kafka.serialization import StringSerializer  # noqa: E402

AVRO_SCHEMA_PATH = REPO_ROOT / "libs" / "schemas" / "avro" / "transaction_v2.avsc"

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("replay_from_silver")


def read_silver(table: str, since: str | None, until: str | None):
    """
    Read the history in event-time order. Ordering matters: `account_state` is an
    unbounded sum, so the final totals are order-independent — but the windowed views
    are not, and a shuffled replay would put transactions in the wrong HOP windows.
    """
    from pipelines.spark.session import create_spark_session
    from pyspark.sql import functions as F

    spark = create_spark_session("replay_from_silver")
    df = spark.read.table(table)

    if since:
        df = df.filter(F.col("event_time") >= F.lit(since).cast("timestamp"))
    if until:
        df = df.filter(F.col("event_time") < F.lit(until).cast("timestamp"))

    total = df.count()
    logger.info(f"{total:,} transactions in {table}"
                f"{f' since {since}' if since else ''}")

    # toLocalIterator streams partition by partition; collect() would pull months of
    # transactions into the driver heap.
    return spark, df.orderBy("event_time", "transaction_id").toLocalIterator(), total


def to_avro(row) -> dict:
    return {
        "transaction_id": row["transaction_id"],
        # The contract stores UTC epoch millis. Spark hands back a datetime.
        "event_time": int(row["event_time"].timestamp() * 1000),
        "from_bank": row["from_bank"],
        "from_account": row["from_account"],
        "to_bank": row["to_bank"],
        "to_account": row["to_account"],
        "amount_paid": float(row["amount_paid"]),
        "pay_currency": row["pay_currency"],
        "amount_received": float(row["amount_received"]),
        "recv_currency": row["recv_currency"],
        "payment_format": row["payment_format"],
        "is_laundering": bool(row["is_laundering"]),
    }


def build_producer(broker: str, schema_registry_url: str) -> SerializingProducer:
    serializer = AvroSerializer(SchemaRegistryClient({"url": schema_registry_url}),
                               AVRO_SCHEMA_PATH.read_text())
    return SerializingProducer({
        "bootstrap.servers": broker,
        "key.serializer": StringSerializer("utf_8"),
        "value.serializer": serializer,
        "linger.ms": 20,
        "batch.num.messages": 10_000,
        "queue.buffering.max.messages": 200_000,
        "compression.type": "snappy",
        "enable.idempotence": True,
        "acks": "all",
    })


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay silver history onto Kafka")
    parser.add_argument("--table", default="lakehouse.silver.transactions")
    parser.add_argument("--topic", default=os.getenv("KAFKA_TOPIC", "transactions.raw"))
    parser.add_argument("--broker", default=os.getenv("KAFKA_BROKER", "localhost:9092"))
    parser.add_argument("--schema-registry",
                        default=os.getenv("SCHEMA_REGISTRY_URL", "http://localhost:8081"))
    parser.add_argument("--since", help="Replay transactions at or after this timestamp")
    parser.add_argument("--until", help="Replay transactions strictly before this timestamp")
    parser.add_argument("--tps", type=int, default=5000,
                        help="Throttle, so the replay does not starve live traffic")
    parser.add_argument("--dry-run", action="store_true",
                        help="Count and show the window, produce nothing")
    args = parser.parse_args()

    spark, rows, total = read_silver(args.table, args.since, args.until)
    if args.dry_run or total == 0:
        logger.info("dry run: nothing produced")
        spark.stop()
        return

    producer = build_producer(args.broker, args.schema_registry)
    period = 1.0 / args.tps if args.tps else 0
    sent = 0
    started = time.monotonic()

    try:
        for row in rows:
            record = to_avro(row)
            # Key by sender node, exactly as the live producers do: Flink's per-sender
            # ordering assumptions depend on it.
            key = f"{record['from_bank']}_{record['from_account']}"

            while True:
                try:
                    producer.produce(topic=args.topic, key=key, value=record)
                    break
                except BufferError:
                    producer.poll(1)

            sent += 1
            if period:
                due = started + sent * period
                delay = due - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
            producer.poll(0)

            if sent % 100_000 == 0:
                rate = sent / (time.monotonic() - started)
                logger.info(f"replayed {sent:,}/{total:,} ({rate:,.0f}/s)")
    finally:
        producer.flush(60)
        spark.stop()

    logger.info(f"done: replayed {sent:,} transactions onto {args.topic}")
    logger.info("now start Flink with an empty state and scan.startup.mode=earliest-offset")


if __name__ == "__main__":
    main()
