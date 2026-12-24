"""Online features for one transaction, and which of them could not be read.

  Feast -> each account's cumulative history: the model's structural features.
  Redis -> the same history kept fresher by Flink, plus the last hour of velocity and fan-in.

Both endpoints are looked up: a mule shows in the receiver's history, not the sender's.

An unreadable store yields the same zeros as an account with no history, so the model input
does not change. `missing` names those inputs, because the two mean opposite things.
"""
import time

from feast import FeatureStore

from libs.features.aml import RECEIVER_FANIN_COLUMNS, SENDER_VELOCITY_COLUMNS
from services.model_serving.src.core.circuit_breaker import redis_breaker
from services.model_serving.src.core.config import settings
from services.model_serving.src.core.metrics import FEATURE_FETCH_LATENCY, FEAST_ERRORS, FEAST_REQUESTS
from services.model_serving.src.services.redis_feature_service import (
    FeatureStoreUnavailable,
    get_account_state,
    get_velocity_features,
)
from services.model_serving.src.utils.feature_validator import (
    DEFAULT_ACCOUNT_STATE,
    DEFAULT_VELOCITY_FEATURES,
    normalize,
)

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
    """Read account history from Feast in one call. Raise when Feast cannot answer.

    An account Feast holds nothing for gets zeros, which is what training recorded for an
    account's first transaction.
    """
    FEAST_REQUESTS.inc()
    try:
        response = store.get_online_features(
            features=ACCOUNT_FEATURES,
            entity_rows=[{"account": node} for node in nodes],
        ).to_dict()
    except Exception:
        FEAST_ERRORS.inc()
        raise

    states = {}
    for i, node in enumerate(nodes):
        row = {k: v[i] for k, v in response.items() if k != "account"}
        states[node] = normalize(row, DEFAULT_ACCOUNT_STATE)
    return states


def account_states(src_node: str, dst_node: str) -> tuple[dict[str, dict], set[str]]:
    """Return each account's history, and the accounts whose history could not be read.

    Order of preference: Redis (current to the last event), Feast (up to a day old), zeros.
    An account counts as unreadable when either store failed and neither supplied a history:
    the store that failed may be the one that had it.
    """
    resolved: dict[str, dict] = {}
    unread: set[str] = set()
    to_fetch = []

    for node in dict.fromkeys((src_node, dst_node)):
        try:
            state = get_account_state(node)
        except FeatureStoreUnavailable:
            unread.add(node)
            state = None
        if state:
            resolved[node] = state
        else:
            to_fetch.append(node)

    if to_fetch:
        try:
            fetched = fetch_account_states(to_fetch)
        except Exception:             # Feast down, or the breaker is open
            unread.update(to_fetch)
        else:
            resolved.update(fetched)
            unread -= {node for node, state in fetched.items() if any(state.values())}

    for node in (src_node, dst_node):
        resolved.setdefault(node, dict(DEFAULT_ACCOUNT_STATE))
    return resolved, unread


def _velocity(node: str) -> tuple[dict, bool]:
    """Return the account's last hour, and whether it was readable."""
    try:
        return get_velocity_features(node), True
    except FeatureStoreUnavailable:
        return dict(DEFAULT_VELOCITY_FEATURES), False


def get_online_features(src_node: str, dst_node: str) -> dict:
    """Return `src_state`, `dst_state`, `velocity`, and `missing`.

    Fan-in is stored under the receiver's own key, so velocity needs two lookups.
    """
    start = time.time()

    states, unread = account_states(src_node, dst_node)
    sender, sender_ok = _velocity(src_node)
    receiver, receiver_ok = _velocity(dst_node)

    velocity = {column: sender[column] for column in SENDER_VELOCITY_COLUMNS}
    velocity.update({column: receiver[column] for column in RECEIVER_FANIN_COLUMNS})

    FEATURE_FETCH_LATENCY.observe((time.time() - start) * 1000)

    missing = [name for name, absent in (
        ("sender_history", src_node in unread),
        ("receiver_history", dst_node in unread),
        ("sender_velocity", not sender_ok),
        ("receiver_velocity", not receiver_ok),
    ) if absent]

    return {
        "src_state": states[src_node],
        "dst_state": states[dst_node],
        "velocity": velocity,
        "missing": missing,
    }
