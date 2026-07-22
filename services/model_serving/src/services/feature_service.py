"""
Online features for one transaction.

Two stores, two roles:

  Feast  -> the account's cumulative money-flow history. These ARE the model's
            structural features (src_outdeg, dst_indeg, src_amt_cum, dst_amt_cum),
            so the score depends on them.
  Redis  -> the last hour of windowed velocity and fan-in, written by Flink. The
            rules engine reads these; the model does not.

Both endpoints are looked up, not just the sender. The receiver's history is what
identifies a mule: money pouring into an account from many senders. A sender-only
lookup — which is what this service used to do — cannot see it.
"""
import time

from feast import FeatureStore

from libs.features.aml import RECEIVER_FANIN_COLUMNS, SENDER_VELOCITY_COLUMNS
from services.model_serving.src.core.circuit_breaker import redis_breaker
from services.model_serving.src.core.config import settings
from services.model_serving.src.core.metrics import FEATURE_FETCH_LATENCY, FEAST_ERRORS, FEAST_REQUESTS
from services.model_serving.src.services.redis_feature_service import (
    get_account_state,
    get_velocity_features,
)
from services.model_serving.src.utils.feature_validator import DEFAULT_ACCOUNT_STATE, normalize

store = FeatureStore(repo_path=settings.FEAST_REPO_PATH)

ACCOUNT_FEATURES = [
    "account_features:out_degree",
    "account_features:out_amount",
    "account_features:in_degree",
    "account_features:in_amount",
    "account_features:distinct_receivers",
    "account_features:distinct_senders",
]


@redis_breaker
def fetch_account_states(nodes: list[str]) -> dict[str, dict]:
    """
    One Feast call for both endpoints. Circuit opens after 5 failures.

    A node absent from the online store gets DEFAULT_ACCOUNT_STATE — all zeros,
    which is exactly what the training frame recorded for an account's first
    transaction. A cold account is not a degraded lookup.
    """
    FEAST_REQUESTS.inc()
    try:
        response = store.get_online_features(
            features=ACCOUNT_FEATURES,
            entity_rows=[{"account": node} for node in nodes],
        ).to_dict()
    except Exception:
        FEAST_ERRORS.inc()
        return {node: dict(DEFAULT_ACCOUNT_STATE) for node in nodes}

    states = {}
    for i, node in enumerate(nodes):
        row = {k: v[i] for k, v in response.items() if k != "account"}
        states[node] = normalize(row, DEFAULT_ACCOUNT_STATE)
    return states


def account_states(src_node: str, dst_node: str) -> dict[str, dict]:
    """
    Three sources, in descending order of freshness. The order is the point.

    1. Redis, written by Flink's running aggregate — current to the last event.
    2. Feast, materialised nightly — up to a day stale.
    3. Zeros — a genuinely cold account.

    Training computed these four features from the rows immediately preceding each
    transaction. Serving them from the nightly snapshot alone meant an account moving
    forty transfers a day was scored with a degree tens of units behind: the same
    feature definition, a different freshness. Flink closes that gap; Feast stays as
    the backfill that repopulates Redis after a flush, and as the offline source of
    truth for training.
    """
    resolved: dict[str, dict] = {}
    missing = []

    for node in (src_node, dst_node):
        state = get_account_state(node)
        if state:
            resolved[node] = state
        else:
            missing.append(node)

    if missing:
        try:
            resolved.update(fetch_account_states(missing))
        except Exception:
            # Circuit open, or no registry. Scoring a cold-looking account is honest
            # degradation: the model sees zero history and leans on the transaction's
            # own features. `feast_errors_total` is what makes it visible.
            pass

    # Feast can also answer without raising and without the entity — a registry that
    # exists but was never materialised for this account. Every requested node must
    # come back with a state, or the caller reads a KeyError as a cold account.
    for node in (src_node, dst_node):
        resolved.setdefault(node, dict(DEFAULT_ACCOUNT_STATE))

    return resolved


def get_online_features(src_node: str, dst_node: str) -> dict:
    """
    Returns:
        {
            "src_state": dict   — sender history   -> src_outdeg, src_amt_cum
            "dst_state": dict   — receiver history -> dst_indeg,  dst_amt_cum
            "velocity":  dict   — the last hour, for the model AND the rules engine
        }
    """
    start = time.time()

    states = account_states(src_node, dst_node)

    # Two lookups, not one. Flink writes each account's velocity and fan-in under that
    # account's OWN key: `distinct_senders_1h` for account X counts who paid X. So the
    # receiver's fan-in lives under the receiver's key, and reading only the sender's
    # would hand the model zeros for the GATHER half of every gather-scatter.
    sender = get_velocity_features(src_node)
    receiver = get_velocity_features(dst_node)

    velocity = {column: sender[column] for column in SENDER_VELOCITY_COLUMNS}
    velocity.update({column: receiver[column] for column in RECEIVER_FANIN_COLUMNS})

    FEATURE_FETCH_LATENCY.observe((time.time() - start) * 1000)

    return {
        "src_state": states.get(src_node, dict(DEFAULT_ACCOUNT_STATE)),
        "dst_state": states.get(dst_node, dict(DEFAULT_ACCOUNT_STATE)),
        "velocity": velocity,
    }
