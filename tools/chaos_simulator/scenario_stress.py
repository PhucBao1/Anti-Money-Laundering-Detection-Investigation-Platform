"""
Stress test scenario — 10,000 tx/min max throughput.

Purpose: measure system limits under peak load.
  - Expected: scoring API p99 < 80ms under 10k RPS
  - Watch: Kafka lag (should stay < 1000 messages)
  - Watch: Redis CPU usage
  - Watch: Flink backpressure

Note: This scenario sends as fast as possible (no throttle).
Run for 1–2 minutes only to avoid overwhelming local infra.

Usage:
    N_TRANSACTIONS=5000 python tools/chaos_simulator/scenario_stress.py
"""

import os
import time
from confluent_kafka import Producer
from tools.chaos_simulator.base_simulator import make_transaction, send_to_kafka

KAFKA_BROKERS   = os.getenv("KAFKA_BROKERS", "localhost:9092")
TOPIC           = os.getenv("KAFKA_TOPIC",   "raw_transactions")
N_TRANSACTIONS  = int(os.getenv("N_TRANSACTIONS", "5000"))
BATCH_SIZE      = 100   # Produce in batches for throughput


def run_stress(producer, topic: str, n_transactions: int) -> dict:
    """Send transactions as fast as possible — no throttling."""
    sent        = 0
    fraud_count = 0
    start       = time.time()

    print(f"[stress_test] Starting {n_transactions} tx with NO throttle (max throughput)")

    for i in range(0, n_transactions, BATCH_SIZE):
        batch_n = min(BATCH_SIZE, n_transactions - i)
        for _ in range(batch_n):
            tx = make_transaction(
                fraud_rate       = 0.01,
                amount_range     = (1_000, 1_000_000),
                is_salary_week   = False,
            )
            send_to_kafka(producer, topic, tx)
            sent        += 1
            fraud_count += tx["is_fraud"]

        producer.flush()   # Flush per batch for throughput measurement

        elapsed = time.time() - start
        actual_tpm = sent / (elapsed / 60) if elapsed > 0 else 0

        if (i // BATCH_SIZE + 1) % 10 == 0:
            print(f"  [stress_test] {sent}/{n_transactions} | {actual_tpm:.0f} tx/min | "
                  f"elapsed={elapsed:.1f}s")

    elapsed = time.time() - start
    summary = {
        "scenario":       "stress_test",
        "sent":           sent,
        "fraud_injected": fraud_count,
        "elapsed_sec":    round(elapsed, 2),
        "avg_tpm":        round(sent / (elapsed / 60), 0) if elapsed > 0 else 0,
        "avg_tps":        round(sent / elapsed, 1) if elapsed > 0 else 0,
    }
    print(f"[stress_test] Done: {summary}")
    print(f"  → Peak throughput: {summary['avg_tpm']:.0f} tx/min ({summary['avg_tps']:.1f} tx/sec)")
    return summary


if __name__ == "__main__":
    producer = Producer({
        "bootstrap.servers": KAFKA_BROKERS,
        "queue.buffering.max.messages": 100_000,
        "queue.buffering.max.kbytes":   131_072,   # 128 MB buffer
        "batch.num.messages":           1_000,
        "linger.ms":                    5,          # Small batch window for throughput
    })

    run_stress(producer, TOPIC, N_TRANSACTIONS)
