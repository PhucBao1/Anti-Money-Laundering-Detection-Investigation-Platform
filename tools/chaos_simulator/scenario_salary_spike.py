"""
Salary spike scenario — 1,500 tx/min, 3% fraud rate.

Simulates end-of-month payday period (day 25–31) in Nigeria:
  - Volume spikes 3× vs normal (everyone transfers salary)
  - USSD channel dominates (60%) — SIM swap fraud window
  - Higher amounts (20k–2M NGN)
  - Fraud rate jumps to 3% (SIM swap, account takeover)

Based on: CBN SIM Swap Advisory 2023, Feedzai Nigerian Fraud Report 2024.

Usage:
    python tools/chaos_simulator/scenario_salary_spike.py
"""

import os
from confluent_kafka import Producer
from tools.chaos_simulator.base_simulator import run_scenario

KAFKA_BROKERS   = os.getenv("KAFKA_BROKERS", "localhost:9092")
TOPIC           = os.getenv("KAFKA_TOPIC",   "raw_transactions")
N_TRANSACTIONS  = int(os.getenv("N_TRANSACTIONS", "3000"))    # 2 minutes at 1500/min
TARGET_PER_MIN  = int(os.getenv("TARGET_PER_MIN",  "1500"))


if __name__ == "__main__":
    producer = Producer({"bootstrap.servers": KAFKA_BROKERS})

    run_scenario(
        producer          = producer,
        topic             = TOPIC,
        n_transactions    = N_TRANSACTIONS,
        fraud_rate        = 0.03,              # 3x normal fraud rate
        target_per_minute = TARGET_PER_MIN,
        channel_weights   = {
            "ussd":   0.60,   # USSD dominant during salary week (SIM swap risk)
            "mobile": 0.25,
            "pos":    0.10,
            "web":    0.04,
            "atm":    0.01,
        },
        amount_range      = (20_000, 2_000_000),   # Larger salary transfers
        is_salary_week    = True,
        scenario_name     = "salary_spike",
    )
