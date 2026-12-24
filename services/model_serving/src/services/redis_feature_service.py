"""
Windowed features from Redis, written by services/feature_materializer.

`get_device_novelty` is gone along with the rest of the device features: the AML
source carries no device_hash, ip_address or location.
"""
import time
from datetime import datetime, timezone

import numpy as np

from libs.features.embeddings import build_embedding_key, unpack_embedding
from services.model_serving.src.core.metrics import (
    FEATURE_FETCH_LATENCY,
    FEATURE_FRESHNESS_SECONDS,
    GNN_EMBEDDING_HITS,
    GNN_EMBEDDING_MISSES,
    REDIS_ERRORS,
    REDIS_HITS,
    REDIS_MISSES,
    STALE_FEATURES,
)
from services.model_serving.src.core.redis_client import redis_binary_client, redis_client
from services.model_serving.src.utils.feature_validator import DEFAULT_VELOCITY_FEATURES

FEATURE_TTL_SECONDS = 300


class FeatureStoreUnavailable(RuntimeError):
    """The store could not be read. Not the same as an account it holds nothing for."""


_INT_FIELDS = ("tx_count_1h", "distinct_receivers_1h", "distinct_banks_1h",
               "tx_count_in_1h", "distinct_senders_1h", "distinct_sender_banks_1h")
_FLOAT_FIELDS = ("total_amount_1h", "avg_amount_1h", "max_amount_1h",
                 "cross_bank_ratio_1h", "total_amount_in_1h", "avg_amount_in_1h")


ACCOUNT_INT_FIELDS = ("out_degree", "in_degree")
ACCOUNT_FLOAT_FIELDS = ("out_amount", "in_amount")


def build_account_key(account_id: str) -> str:
    # Mirrored by feature_materializer.redis_sink._account_key.
    return f"fraud:feature:account:{account_id}"


def get_account_state(account_id: str) -> dict | None:
    """
    The account's running money-flow totals, kept current by Flink.

    Returns None on a miss, so the caller can fall back to Feast's daily snapshot
    rather than mistaking an unwritten key for an account with no history. No
    freshness check: unlike velocity, this value does not go stale — an account's
    cumulative totals are still true tomorrow.

    Raises FeatureStoreUnavailable when Redis cannot be read.
    """
    try:
        data = redis_client.hgetall(build_account_key(account_id))
        if not data:
            REDIS_MISSES.inc()
            return None

        REDIS_HITS.inc()
        state = {f: int(data[f]) for f in ACCOUNT_INT_FIELDS if f in data}
        state.update({f: float(data[f]) for f in ACCOUNT_FLOAT_FIELDS if f in data})
        return state or None

    except Exception as exc:
        REDIS_ERRORS.inc()
        raise FeatureStoreUnavailable(f"account state for {account_id}") from exc


def build_velocity_key(account_id: str) -> str:
    # Single source of truth for the velocity key — mirrored by the writer in
    # services/feature_materializer/src/redis_sink.py. `account_id` is the graph
    # node "<bank>_<account>", never a bare account number.
    return f"fraud:feature:velocity:{account_id}"


def validate_feature_freshness(updated_at: str | None) -> bool:
    if updated_at is None:
        return False

    age = (datetime.now(timezone.utc) - datetime.fromisoformat(updated_at)).total_seconds()
    FEATURE_FRESHNESS_SECONDS.set(age)

    if age > FEATURE_TTL_SECONDS:
        STALE_FEATURES.inc()
        return False
    return True


def get_velocity_features(account_id: str) -> dict:
    """
    Sender velocity and receiver fan-in for one account, or defaults.

    Both Flink views write disjoint fields into this one hash, so a key may hold
    only the sender half, only the receiver half, or both. Missing fields fall back
    to their defaults rather than raising: an account that has sent but not received
    genuinely has no fan-in.

    Raises FeatureStoreUnavailable when Redis cannot be read.
    """
    start = time.time()
    try:
        data = redis_client.hgetall(build_velocity_key(account_id))
        FEATURE_FETCH_LATENCY.observe((time.time() - start) * 1000)

        if not data:
            REDIS_MISSES.inc()
            return dict(DEFAULT_VELOCITY_FEATURES)

        REDIS_HITS.inc()
        if not validate_feature_freshness(data.get("updated_at")):
            return dict(DEFAULT_VELOCITY_FEATURES)

        features = dict(DEFAULT_VELOCITY_FEATURES)
        features.update({f: int(data[f]) for f in _INT_FIELDS if f in data})
        features.update({f: float(data[f]) for f in _FLOAT_FIELDS if f in data})
        return features

    except Exception as exc:
        REDIS_ERRORS.inc()
        raise FeatureStoreUnavailable(f"velocity for {account_id}") from exc


def get_embeddings(*nodes: str) -> tuple[np.ndarray | None, ...]:
    """
    The GraphSAGE embedding for each account, or None where there is not one.

    One round trip for both endpoints. At a 4 ms latency budget, two sequential GETs is two
    network waits where one will do, and the sender's vector is never needed before the
    receiver's.

    NONE, NOT ZEROS — and the caller decides.

    A zero vector is a legitimate embedding: it is exactly what the network was trained to see
    for an account absent from the training graph, so the head has a learned response to it.
    But "this account is genuinely new" and "the nightly materialisation did not run" produce
    the identical vector, and only one of them is fine. Returning None makes the caller face
    that, and makes the miss COUNTABLE — if `GNN_EMBEDDING_MISSES` climbs from 3% to 90%, the
    batch job is broken, and no metric on the model itself would ever show it.
    """
    start = time.time()
    try:
        blobs = redis_binary_client.mget([build_embedding_key(n) for n in nodes])
        FEATURE_FETCH_LATENCY.observe((time.time() - start) * 1000)
    except Exception as exc:
        REDIS_ERRORS.inc()
        GNN_EMBEDDING_MISSES.inc(len(nodes))
        raise FeatureStoreUnavailable("graph embeddings") from exc

    out = []
    for blob in blobs:
        if blob is None:
            GNN_EMBEDDING_MISSES.inc()
            out.append(None)
            continue
        try:
            out.append(unpack_embedding(blob))
            GNN_EMBEDDING_HITS.inc()
        except ValueError:
            # A malformed blob is a WRITER bug, and scoring against reinterpreted bytes is
            # worse than not scoring at all. Count it and fall back to the cold-start path.
            REDIS_ERRORS.inc()
            GNN_EMBEDDING_MISSES.inc()
            out.append(None)
    return tuple(out)
