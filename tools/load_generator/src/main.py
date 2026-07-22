"""
Replay the IBM AML transaction CSV into Kafka as Avro `transaction_v2` records.

This is the ONLY producer on `transactions.raw` besides services/ingestion_api,
and it must speak the same contract — Flink's `avro-confluent` source cannot
deserialize schemaless JSON, which is what this tool used to emit.

Why the code looks the way it does
----------------------------------
1. EVENT-TIME ORDER. The source file is only *roughly* time-ordered: stragglers
   appear thousands of rows after their timestamp. Replaying in file order would
   feed Flink a stream whose watermark jumps backwards, and every windowed
   velocity feature would silently drop late rows. So we sort the replay window
   by timestamp before producing.

2. THE SORT IS IN MEMORY, so the window is bounded by `--max-rows`. A full 31.9M
   row sort is possible but pointless for a demo; pick a window, replay it whole.

3. KEY = SENDER NODE, not the account number. Account ids repeat across banks in
   this dataset, so keying on the account alone routes two distinct accounts to
   the same partition and merges their velocity state. Keying by sender also
   gives Flink per-sender ordering, which the fan-out / velocity features assume.

4. DETERMINISTIC transaction_id (`make_transaction_id`) — the CSV has no id
   column. Same row always hashes to the same id, so a re-replay is idempotent:
   Kafka redelivery and the Spark MERGE into bronze both dedup on it.

5. LATE EVENTS are injected on purpose. Real streams are out-of-order; holding a
   small fraction of rows back by a few seconds is what exercises Flink's
   watermark and allowed-lateness config. Without them the pipeline is never
   tested against the case it exists to handle.
"""
from __future__ import annotations

import argparse
import heapq
import logging
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from confluent_kafka import SerializingProducer
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroSerializer
from confluent_kafka.serialization import StringSerializer

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from libs.schemas.pydantic_models.transaction import TransactionRequest  # noqa: E402

AVRO_SCHEMA_PATH = REPO_ROOT / "libs" / "schemas" / "avro" / "transaction_v2.avsc"

# The raw CSV has two columns literally named "Account" (from / to), so pandas
# would mangle the second into "Account.1". Name them ourselves. Note the source
# column order: Amount Received comes BEFORE Amount Paid.
RAW_COLUMNS = [
    "timestamp", "from_bank", "from_account", "to_bank", "to_account",
    "amount_received", "recv_currency", "amount_paid", "pay_currency",
    "payment_format", "is_laundering",
]
TIMESTAMP_FORMAT = "%Y/%m/%d %H:%M"

# Bank codes and account ids carry significant leading zeros ("020", "03196").
# Read as strings or "020" becomes 20 and stops matching the account file.
DTYPES = {"from_bank": str, "from_account": str, "to_bank": str, "to_account": str}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("aml_replay")


def to_millis(event_time: datetime) -> int:
    """Source timestamps are naive; the contract stores UTC epoch millis."""
    return int(event_time.replace(tzinfo=timezone.utc).timestamp() * 1000)


def to_avro_record(txn: TransactionRequest) -> dict[str, Any]:
    return {
        "transaction_id": txn.transaction_id,
        "event_time": to_millis(txn.event_time),
        "from_bank": txn.from_bank,
        "from_account": txn.from_account,
        "to_bank": txn.to_bank,
        "to_account": txn.to_account,
        "amount_paid": txn.amount_paid,
        "pay_currency": txn.pay_currency,
        "amount_received": txn.amount_received,
        "recv_currency": txn.recv_currency,
        "payment_format": txn.payment_format,
        "is_laundering": bool(txn.is_laundering),
    }


def load_window(csv_path: Path, max_rows: int | None) -> pd.DataFrame:
    df = pd.read_csv(csv_path, names=RAW_COLUMNS, header=0, nrows=max_rows, dtype=DTYPES)
    df["timestamp"] = pd.to_datetime(df["timestamp"], format=TIMESTAMP_FORMAT)
    # Stable sort keeps same-minute rows in file order — the source resolution is
    # one minute, so ties are common and arbitrary reordering would be noise.
    df = df.sort_values("timestamp", kind="stable").reset_index(drop=True)
    span = df["timestamp"].iloc[-1] - df["timestamp"].iloc[0]
    logger.info(f"loaded {len(df):,} rows spanning {span} "
                f"({df['timestamp'].iloc[0]} -> {df['timestamp'].iloc[-1]})")
    return df


class AmlReplayProducer:
    def __init__(self, broker: str, topic: str, schema_registry_url: str):
        self.topic = topic
        schema_str = AVRO_SCHEMA_PATH.read_text()
        serializer = AvroSerializer(SchemaRegistryClient({"url": schema_registry_url}), schema_str)
        self.producer = SerializingProducer({
            "bootstrap.servers": broker,
            "key.serializer": StringSerializer("utf_8"),
            "value.serializer": serializer,
            "linger.ms": 5,
            "batch.num.messages": 1000,
            "queue.buffering.max.messages": 100_000,
            # Idempotence dedups broker-side retries. Row-level dedup is a
            # different problem, solved by the deterministic transaction_id.
            "enable.idempotence": True,
            "max.in.flight.requests.per.connection": 5,
            "retries": 5,
        })
        self.sent = 0
        self.rejected = 0

    def _on_delivery(self, err, _msg):
        if err is not None:
            logger.error(f"delivery failed: {err}")

    def send(self, row: dict[str, Any]) -> None:
        try:
            txn = TransactionRequest(
                event_time=row["timestamp"],
                from_bank=row["from_bank"], from_account=row["from_account"],
                to_bank=row["to_bank"], to_account=row["to_account"],
                amount_paid=float(row["amount_paid"]), pay_currency=row["pay_currency"],
                amount_received=float(row["amount_received"]), recv_currency=row["recv_currency"],
                payment_format=row["payment_format"],
                is_laundering=bool(int(row["is_laundering"])),
            ).with_derived_id()
        except Exception as exc:  # contract violation in the source data
            self.rejected += 1
            if self.rejected <= 5:
                logger.warning(f"rejected row (contract violation): {exc}")
            return

        while True:
            try:
                self.producer.produce(topic=self.topic, key=txn.sender_node,
                                      value=to_avro_record(txn), on_delivery=self._on_delivery)
                break
            except BufferError:
                # Local queue full: drain it rather than recursing (the old code
                # recursed and could blow the stack under sustained backpressure).
                self.producer.poll(1)
        self.sent += 1

    def flush(self) -> None:
        self.producer.flush(timeout=30)


def replay(df: pd.DataFrame, prod: AmlReplayProducer, tps: int | None, speedup: float | None,
           late_rate: float, late_delay_s: float) -> None:
    """
    Pacing is either a fixed rate (`--tps`) or event-time faithful (`--speedup`,
    where 3600 means one hour of event time per wall-clock second).

    Late events wait in a min-heap keyed by their wall-clock due time, so they are
    emitted out of order relative to the main stream — exactly what a watermark
    with allowed lateness must cope with.
    """
    rows = df.to_dict(orient="records")
    delayed: list[tuple[float, int, dict]] = []
    started = time.monotonic()
    t0 = df["timestamp"].iloc[0]
    period = 1.0 / tps if tps else None

    for i, row in enumerate(rows):
        now = time.monotonic()
        while delayed and delayed[0][0] <= now:
            prod.send(heapq.heappop(delayed)[2])

        if random.random() < late_rate:
            heapq.heappush(delayed, (now + late_delay_s, i, row))
        else:
            prod.send(row)

        if speedup:
            due = started + (row["timestamp"] - t0).total_seconds() / speedup
            sleep_for = due - time.monotonic()
            if sleep_for > 0:
                time.sleep(sleep_for)
        elif period:
            time.sleep(period)
        prod.producer.poll(0)

        if prod.sent and prod.sent % 5000 == 0:
            logger.info(f"sent {prod.sent:,} ({prod.rejected} rejected, {len(delayed)} late in flight)")

    for _, _, row in sorted(delayed):
        prod.send(row)


def main() -> None:
    p = argparse.ArgumentParser(description="Replay IBM AML transactions into Kafka (Avro v2)")
    # Env defaults so the container needs no CMD args: inside compose the broker is
    # `broker:29092`, from the host it is `localhost:9092` (different listeners).
    p.add_argument("--dataset", default=os.getenv("AML_DATASET", str(REPO_ROOT / "data" / "HI-Medium_Trans.csv")))
    p.add_argument("--broker", default=os.getenv("KAFKA_BROKER", "localhost:9092"))
    p.add_argument("--topic", default=os.getenv("KAFKA_TOPIC", "transactions.raw"))
    p.add_argument("--schema-registry", default=os.getenv("SCHEMA_REGISTRY_URL", "http://localhost:8081"))
    p.add_argument("--max-rows", type=int, default=500_000,
                   help="Replay window; the sort is in memory. None replays the whole file.")
    pace = p.add_mutually_exclusive_group()
    pace.add_argument("--tps", type=int, default=200, help="Fixed messages per second")
    pace.add_argument("--speedup", type=float,
                      help="Event-time replay: 3600 = one hour of event time per second")
    p.add_argument("--late-event-rate", type=float, default=0.02)
    p.add_argument("--late-delay-seconds", type=float, default=5.0)
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()

    random.seed(args.seed)
    df = load_window(Path(args.dataset), args.max_rows)
    prod = AmlReplayProducer(args.broker, args.topic, args.schema_registry)
    mode = "unlimited" if args.tps == 0 and not args.speedup else (
        "speedup x%g" % args.speedup if args.speedup else f"{args.tps} tps")
    logger.info(f"replaying into '{args.topic}' ({mode})")

    started = time.monotonic()
    try:
        replay(df, prod, None if args.speedup else args.tps, args.speedup,
               args.late_event_rate, args.late_delay_seconds)
    except KeyboardInterrupt:
        logger.info("interrupted; flushing buffer")
    finally:
        prod.flush()
        elapsed = max(time.monotonic() - started, 1e-9)
        logger.info(f"done: {prod.sent:,} sent, {prod.rejected} rejected in {elapsed:.1f}s "
                    f"— {prod.sent / elapsed:,.0f} msg/s")


if __name__ == "__main__":
    main()
