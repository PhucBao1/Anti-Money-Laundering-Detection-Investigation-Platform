"""
Normal day scenario — 500 tx/min, 1% fraud rate.

Simulates a typical weekday between 8am–6pm WAT.
Channel mix: mobile 40%, USSD 25%, POS 20%, web 10%, ATM 5%.
Amount: 5k–500k NGN.

Usage:
    python tools/chaos_simulator/scenario_normal.py

Or via Docker:
    docker compose -f platform/compose/docker-compose.apps.yml run chaos-simulator python scenario_normal.py
"""

import os
from confluent_kafka import Producer
from tools.chaos_simulator.base_simulator import run_scenario

KAFKA_BROKERS   = os.getenv("KAFKA_BROKERS", "localhost:9092")
TOPIC           = os.getenv("KAFKA_TOPIC",   "raw_transactions")
N_TRANSACTIONS  = int(os.getenv("N_TRANSACTIONS", "1000"))    # 2 minutes at 500/min
TARGET_PER_MIN  = int(os.getenv("TARGET_PER_MIN",  "500"))


if __name__ == "__main__":
    producer = Producer({"bootstrap.servers": KAFKA_BROKERS})

    run_scenario(
        producer          = producer,
        topic             = TOPIC,
        n_transactions    = N_TRANSACTIONS,
        fraud_rate        = 0.01,
        target_per_minute = TARGET_PER_MIN,
        channel_weights   = {"mobile": 0.40, "ussd": 0.25, "pos": 0.20, "web": 0.10, "atm": 0.05},
        amount_range      = (5_000, 500_000),
        is_salary_week    = False,
        scenario_name     = "normal_day",
    )
