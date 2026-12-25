"""
Defaults for the online features, and what each default actually means.

DEFAULT_ACCOUNT_STATE is not a fallback in the "any value will do" sense: an
account absent from the online store is genuinely an account with no prior
history, and zeros are exactly what the training frame recorded for a first
transaction. Serving a cold account with zeros is correct, not degraded.

DEFAULT_VELOCITY_FEATURES means "no activity in the last hour". A Redis outage
therefore looks the same as a quiet account, which is a real limitation: it silences
the rules engine rather than raising. The structural features the model consumes
come from Feast, so the score itself does not depend on this path.
"""

DEFAULT_ACCOUNT_STATE = {
    "out_degree": 0,
    "out_amount": 0.0,
    "in_degree": 0,
    "in_amount": 0.0,
    "distinct_receivers": 0,
    "distinct_senders": 0,
}

DEFAULT_VELOCITY_FEATURES = {
    # Sender side — Flink sender_velocity_1h
    "tx_count_1h": 0,
    "total_amount_1h": 0.0,
    "avg_amount_1h": 0.0,
    "max_amount_1h": 0.0,
    "distinct_receivers_1h": 0,
    "distinct_banks_1h": 0,
    "cross_bank_ratio_1h": 0.0,
    # Receiver side — Flink receiver_fanin_1h
    "tx_count_in_1h": 0,
    "total_amount_in_1h": 0.0,
    "avg_amount_in_1h": 0.0,
    "distinct_senders_1h": 0,
    "distinct_sender_banks_1h": 0,
}


def normalize(features: dict, defaults: dict) -> dict:
    """Fill missing or null values from `defaults`, dropping unknown keys."""
    return {key: (features.get(key) if features.get(key) is not None else default)
            for key, default in defaults.items()}
