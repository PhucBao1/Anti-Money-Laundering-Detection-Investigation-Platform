"""IBM AML dataset — schema, paths, feature definitions.

Dataset: IBM "Transactions for Anti-Money Laundering" (NeurIPS 2023 benchmark).
Edge-level label (`Is Laundering`) on account->account transfers, with 15 graph
typologies (STACK / CYCLE / FAN-OUT / GATHER-SCATTER ...). Unlike the previous
Nigerian dataset, laundering here IS a designed function of graph structure, so
the signal is genuinely learnable (see docs/roadmap/phase-02-ml-uplift.md).
"""
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"

TRANS_PATH = DATA_DIR / "HI-Medium_Trans.csv"
ACCOUNTS_PATH = DATA_DIR / "HI-Medium_accounts.csv"
PATTERNS_PATH = DATA_DIR / "HI-Medium_Patterns.txt"

# The raw CSV has two columns literally named "Account" (from / to) — read with
# explicit names so pandas doesn't mangle the second into "Account.1".
RAW_COLUMNS = [
    "timestamp", "from_bank", "from_account", "to_bank", "to_account",
    "amount_received", "recv_currency", "amount_paid", "pay_currency",
    "pay_format", "is_laundering",
]
TIMESTAMP_FORMAT = "%Y/%m/%d %H:%M"
TARGET = "is_laundering"

# Per-transaction (edge) features — all event-time safe (prior rows only).
BASE_FEATURES = [
    # transaction intrinsics
    "log_paid", "log_recv", "amt_ratio", "same_currency",
    "cross_bank", "self_loop", "hour", "dow",
    "recv_currency_c", "pay_currency_c", "pay_format_c",
    # point-in-time structural (money-flow) — cumulative over the account's whole life
    "src_outdeg", "dst_indeg", "src_amt_cum", "dst_amt_cum",
]

# BASE_FEATURES answer "has this account ever moved money"; these answer "is it moving
# money RIGHT NOW, and to how many people". The AML typologies are bursts: STACK and
# CYCLE chain accounts within hours, GATHER-SCATTER funnels and fans out. A lifetime
# degree cannot distinguish a busy legitimate hub from a mule mid-burst.
VELOCITY_FEATURES = [
    # sender side — services/streaming_engine/src/streaming_engine/sql/views/sender_velocity_1h.sql
    "tx_count_1h", "total_amount_1h", "avg_amount_1h", "max_amount_1h",
    "distinct_receivers_1h", "distinct_banks_1h", "cross_bank_ratio_1h",
    # receiver side — receiver_fanin_1h.sql. The GATHER half, invisible from the sender.
    "tx_count_in_1h", "total_amount_in_1h", "avg_amount_in_1h",
    "distinct_senders_1h", "distinct_sender_banks_1h",
]

EDGE_FEATURES = BASE_FEATURES + VELOCITY_FEATURES

# Continuous columns to standardise for the linear / GNN path. Binary flags and
# categorical codes are excluded; trees need no scaling at all.
SCALED_FEATURES = [
    "log_paid", "log_recv", "amt_ratio",
    "src_outdeg", "dst_indeg", "src_amt_cum", "dst_amt_cum",
]

# Node features for the GNN, built from TRAIN edges only (never test structure).
NODE_FEATURES = ["out_degree", "out_amount", "in_degree", "in_amount"]

# Temporal 3-way split: fit on train, tune/early-stop on val, report once on test.
TRAIN_FRACTION = 0.70
VAL_FRACTION = 0.15  # test gets the remaining 0.15

# Laundering is ~0.05-0.1% of rows and temporally sparse early in the file: too
# small an `nrows` starves the training split of positives (a 1.5M-row slice left
# only ~38 positives and collapsed LightGBM from 0.81 -> 0.54 ROC-AUC).
MIN_TRAIN_POSITIVES = 300
