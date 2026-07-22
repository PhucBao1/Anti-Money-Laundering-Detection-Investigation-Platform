"""
Shared utilities for all transaction simulator scenarios.
"""

from __future__ import annotations

import json
import random
import time
import uuid
from datetime import datetime, timezone


NIGERIAN_STATES = [
    "Lagos", "Abuja", "Kano", "Rivers", "Oyo", "Anambra",
    "Delta", "Edo", "Kaduna", "Ogun",
]

PAYMENT_CHANNELS = ["ussd", "mobile", "pos", "web", "atm"]

MERCHANT_CATEGORIES = [
    "retail", "telecom", "food", "transport", "utility",
    "gambling", "crypto_exchange", "fuel",
]

# Lat/lon bounding box for Nigeria
LAT_MIN, LAT_MAX = 4.27, 13.89
LON_MIN, LON_MAX = 2.69, 14.68


def random_account(prefix: str = "ACC-NG") -> str:
    return f"{prefix}-{random.randint(100_000, 999_999)}"


def random_amount(min_ngn: float, max_ngn: float) -> float:
    return round(random.uniform(min_ngn, max_ngn), 2)


def make_transaction(
    fraud_rate:       float = 0.01,
    channel_weights:  dict  = None,
    amount_range:     tuple = (5_000, 500_000),
    is_salary_week:   bool  = False,
) -> dict:
    """Generate a single synthetic Nigerian transaction."""
    channels = channel_weights or {
        "mobile": 0.40, "ussd": 0.25, "pos": 0.20, "web": 0.10, "atm": 0.05,
    }
    channel  = random.choices(list(channels.keys()), weights=list(channels.values()))[0]
    is_fraud = random.random() < fraud_rate

    amount = random_amount(*amount_range)
    if is_salary_week:
        amount *= random.uniform(1.5, 4.0)  # Salary week = bigger transfers

    return {
        "transaction_id":   str(uuid.uuid4()),
        "sender_account":   random_account("ACC-NG"),
        "receiver_account": random_account("ACC-NG"),
        "amount_ngn":       amount,
        "payment_channel":  channel,
        "merchant_category": random.choice(MERCHANT_CATEGORIES),
        "device_hash":      f"dev-{random.randint(1, 50_000):05d}",
        "latitude":         round(random.uniform(LAT_MIN, LAT_MAX), 4),
        "longitude":        round(random.uniform(LON_MIN, LON_MAX), 4),
        "state":            random.choice(NIGERIAN_STATES),
        "is_fraud":         int(is_fraud),
        "is_salary_week":   int(is_salary_week),
        "timestamp":        datetime.now(timezone.utc).isoformat(),
    }


def send_to_kafka(producer, topic: str, tx: dict) -> None:
    producer.produce(
        topic,
        key=tx["sender_account"].encode("utf-8"),
        value=json.dumps(tx).encode("utf-8"),
    )


def throttle(target_per_minute: int) -> None:
    """Sleep to maintain target throughput."""
    if target_per_minute > 0:
        time.sleep(60.0 / target_per_minute)


def run_scenario(
    producer,
    topic:             str,
    n_transactions:    int,
    fraud_rate:        float,
    target_per_minute: int,
    channel_weights:   dict = None,
    amount_range:      tuple = (5_000, 500_000),
    is_salary_week:    bool = False,
    scenario_name:     str = "scenario",
) -> dict:
    """Core loop shared by all scenarios."""
    sent = 0
    fraud_count = 0
    start = time.time()

    print(f"[{scenario_name}] Starting: {n_transactions} tx @ {target_per_minute}/min "
          f"| fraud_rate={fraud_rate:.1%}")

    for i in range(n_transactions):
        tx = make_transaction(
            fraud_rate=fraud_rate,
            channel_weights=channel_weights,
            amount_range=amount_range,
            is_salary_week=is_salary_week,
        )
        send_to_kafka(producer, topic, tx)
        sent += 1
        fraud_count += tx["is_fraud"]
        throttle(target_per_minute)

        if (i + 1) % 100 == 0:
            elapsed = time.time() - start
            actual_tpm = sent / (elapsed / 60) if elapsed > 0 else 0
            print(f"  [{scenario_name}] {sent}/{n_transactions} sent | "
                  f"actual={actual_tpm:.0f}/min | fraud={fraud_count}")

    producer.flush()
    elapsed = time.time() - start
    summary = {
        "scenario":       scenario_name,
        "sent":           sent,
        "fraud_injected": fraud_count,
        "fraud_rate_pct": round(fraud_count / sent * 100, 2) if sent else 0,
        "elapsed_sec":    round(elapsed, 1),
        "avg_tpm":        round(sent / (elapsed / 60), 0) if elapsed > 0 else 0,
    }
    print(f"[{scenario_name}] Done: {summary}")
    return summary
