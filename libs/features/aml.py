"""
The model's feature vector, built once and used by both training and serving.

`ml/aml/data.engineer_features` computes these columns for a whole DataFrame at
training time. This module computes the same 15 numbers for ONE transaction at
scoring time. They must agree exactly, and `tests/unit/test_aml_features.py`
checks that against real rows — a second implementation of a feature definition is
train/serve skew waiting to happen.

Where the numbers come from
---------------------------
Eleven are functions of the transaction itself.
Four are the account's history, which production cannot recompute per request:

    src_outdeg   = how many transactions the sender had sent BEFORE this one
    dst_indeg    = how many the receiver had received before
    src_amt_cum  = log1p(money the sender had sent before)
    dst_amt_cum  = log1p(money the receiver had received before)

These come from the online store, materialised from
`lakehouse.gold_serving.account_features` — the same aggregation the training
frame builds with a prior-rows-only window. Serving reads a value that is stale by
at most one materialisation cycle; training reads the value as of the exact prior
row. That gap is real and worth stating, but it is a freshness gap, not a
definition gap.
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Mapping

# Order matters: LightGBM was fit on this column order.
BASE_COLUMNS = [
    "log_paid", "log_recv", "amt_ratio", "same_currency",
    "cross_bank", "self_loop", "hour", "dow",
    "recv_currency_c", "pay_currency_c", "pay_format_c",
    "src_outdeg", "dst_indeg", "src_amt_cum", "dst_amt_cum",
]

# The windowed features, split by WHOSE Redis hash they live in. Flink writes each
# account's velocity and fan-in under that account's own key, so the receiver's fan-in
# is read from the RECEIVER's hash — not the sender's.
SENDER_VELOCITY_COLUMNS = [
    "tx_count_1h", "total_amount_1h", "avg_amount_1h", "max_amount_1h",
    "distinct_receivers_1h", "distinct_banks_1h", "cross_bank_ratio_1h",
]
RECEIVER_FANIN_COLUMNS = [
    "tx_count_in_1h", "total_amount_in_1h", "avg_amount_in_1h",
    "distinct_senders_1h", "distinct_sender_banks_1h",
]

FEATURE_COLUMNS = BASE_COLUMNS + SENDER_VELOCITY_COLUMNS + RECEIVER_FANIN_COLUMNS

# Columns LightGBM must treat as nominal, else it reads Euro(4) < Ruble(6).
CATEGORICAL_COLUMNS = ["recv_currency_c", "pay_currency_c", "pay_format_c"]


# ==========================================================================================
# THE GRAPH, AS 64 MORE COLUMNS.
#
# Measured, on 300k held-out rows: zero the node embeddings and the GraphSAGE head collapses
# from 0.1963 PR-AUC to 0.0363. The graph carries real signal — a 5.4x collapse is not noise.
#
# But GraphSAGE still loses to LightGBM (0.4689), and it loses for a reason that has nothing to
# do with the graph: its classifier is a three-layer MLP, and an MLP loses to 3,861 boosted
# trees on TABULAR features. IBM's own benchmark says the same thing — MLP-tabular scores 24%
# and our GraphSAGE lands at 25.9%. It is performing exactly like a tabular MLP that happens to
# have a graph attached.
#
# So stop asking the MLP to be the model. Take the signal the convolutions found and hand it to
# the classifier that is actually good at this kind of data:
#
#     LightGBM( 27 transaction features + h_src(32) + h_dst(32) )   = 91
#
# The embeddings are already in Redis and ensemble_service already fetches them for the GNN
# head. This costs one wider vector, not a new lookup.
#
# WHICH CONTRACT A MODEL WANTS IS THE BUNDLE'S TO DECLARE, NOT THIS MODULE'S TO ASSUME. A
# 27-feature model is a legitimate deployment — it is what is in Production right now, and it
# is what every rollback lands on. So `feature_vector` takes the embeddings and uses them only
# if asked, and model_registry checks the model against the contract it actually declares.
# ==========================================================================================
EMBEDDING_DIM = 32
GRAPH_COLUMNS = ([f"h_src_{i}" for i in range(EMBEDDING_DIM)]
                 + [f"h_dst_{i}" for i in range(EMBEDDING_DIM)])

GRAPH_FEATURE_COLUMNS = FEATURE_COLUMNS + GRAPH_COLUMNS      # 91

UNSEEN_CATEGORY = -1

# An account with no history. Not None: the model was trained on zeros for an
# account's first transaction, so a cold start must look the same at serving time.
EMPTY_ACCOUNT_STATE = {"out_degree": 0, "out_amount": 0.0,
                       "in_degree": 0, "in_amount": 0.0}


def encode(value: str | None, vocabulary: Mapping[str, int]) -> int:
    """
    Map a category to its training-time code; anything unseen becomes -1.

    Case-insensitive on purpose. The encoders were fitted on the raw CSV values
    ("ACH", "Credit Card"), while the ingestion contract normalises payment_format
    to lower case before it ever reaches Kafka. A case-sensitive lookup would
    therefore return -1 for EVERY live transaction while training saw a real code —
    a skew that no error surfaces, because -1 is a legal value.
    """
    if value is None:
        return UNSEEN_CATEGORY
    key = value.strip().lower()
    for name, code in vocabulary.items():
        if name.strip().lower() == key:
            return code
    return UNSEEN_CATEGORY


def build_features(
    *,
    event_time: datetime,
    from_bank: str,
    from_account: str,
    to_bank: str,
    to_account: str,
    amount_paid: float,
    pay_currency: str,
    amount_received: float,
    recv_currency: str,
    payment_format: str,
    src_state: Mapping[str, Any] | None,
    dst_state: Mapping[str, Any] | None,
    encoders: Mapping[str, Mapping[str, int]],
    velocity: Mapping[str, Any] | None = None,
) -> dict[str, float]:
    """
    Return the model features for one transaction, keyed by column name.

    `velocity` carries the twelve windowed values the caller assembled from the two
    Redis hashes — the sender's and the receiver's. A missing key is zero, which is
    what the training frame recorded for an account with no activity in the window.
    """
    src = src_state or EMPTY_ACCOUNT_STATE
    dst = dst_state or EMPTY_ACCOUNT_STATE
    window = velocity or {}

    features = {
        column: float(window.get(column, 0.0))
        for column in SENDER_VELOCITY_COLUMNS + RECEIVER_FANIN_COLUMNS
    }
    features.update({
        "log_paid": math.log1p(amount_paid),
        "log_recv": math.log1p(amount_received),
        # The epsilon is part of the trained definition, not defensive padding.
        "amt_ratio": amount_paid / (amount_received + 1e-6),
        "same_currency": int(recv_currency == pay_currency),
        "cross_bank": int(from_bank != to_bank),
        "self_loop": int(from_bank == to_bank and from_account == to_account),
        "hour": event_time.hour,
        # Monday=0, matching pandas' dt.dayofweek, which is what the model saw.
        "dow": event_time.weekday(),
        "recv_currency_c": encode(recv_currency, encoders["recv_currency"]),
        "pay_currency_c": encode(pay_currency, encoders["pay_currency"]),
        "pay_format_c": encode(payment_format, encoders["pay_format"]),
        "src_outdeg": float(src["out_degree"]),
        "dst_indeg": float(dst["in_degree"]),
        "src_amt_cum": math.log1p(float(src["out_amount"])),
        "dst_amt_cum": math.log1p(float(dst["in_amount"])),
    })
    return features


def feature_vector(features: Mapping[str, float],
                   columns: list[str] | None = None,
                   h_src=None, h_dst=None) -> list[float]:
    """
    Order the features the way the model was fit — and only the ones it was fit on.

    `columns` is the bundle's own `feature_columns`. Passing it, rather than reading a module
    constant, is the point: a 27-feature model and a 91-feature model are both legitimate, and
    which one is deployed is a property of the ARTIFACT, not of this file. The alternative —
    a module constant that has to be edited whenever the winning model changes — is how a
    15-feature .pkl came to be served by code that built 27, and every request 500'd.

    When the model wants the graph columns, the two 32-vectors are appended in the order
    GRAPH_COLUMNS declares: h_src first, then h_dst. A missing embedding is passed as `None`
    and lands as zeros — see the cold-start note in services/gnn_head.py.
    """
    columns = list(columns) if columns is not None else FEATURE_COLUMNS

    values = [float(features[column]) for column in columns if column in features]

    if any(column.startswith("h_") for column in columns):
        zeros = [0.0] * EMBEDDING_DIM
        values.extend(float(v) for v in (h_src if h_src is not None else zeros))
        values.extend(float(v) for v in (h_dst if h_dst is not None else zeros))

    if len(values) != len(columns):
        raise ValueError(
            f"the model wants {len(columns)} features and this request built {len(values)}. "
            f"Missing: {sorted(set(columns) - set(features) - set(GRAPH_COLUMNS))}")
    return values
