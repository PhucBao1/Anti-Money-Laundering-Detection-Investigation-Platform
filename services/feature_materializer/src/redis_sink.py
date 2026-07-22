import os
from datetime import datetime, timezone

import redis


class RedisFeatureSink:
    """
    Online-feature sink for REAL-TIME windowed features only.

    Batch features (the point-in-time aggregates in Iceberg gold) are NOT written
    here — they reach Redis via `feast materialize` and are read by model_serving
    through the Feast SDK.

    Windowed features bypass Feast's batch materialize because they change within
    the hour:
      Flink sender_velocity_1h  -> Kafka(fraud.velocity.features) -> here -> Redis
      Flink receiver_fanin_1h   -> Kafka(fraud.fanin.features)    -> here -> Redis
    Both land under one key per account and are read directly by
    model_serving.redis_feature_service.get_velocity_features.

    Key convention MUST match that reader exactly: `fraud:feature:velocity:{account}`.
    (Previously this wrote `feature:velocity:` while the reader used
    `fraud:feature:velocity:` — an off-by-a-prefix skew that silently
    starved every scoring request of velocity features.)
    """

    VELOCITY_TTL_SECONDS = 300  # 5 min — must exceed model_serving FEATURE_TTL_SECONDS

    def __init__(self, host=None, port=None):
        self.client = redis.Redis(
            host=host or os.environ.get("REDIS_HOST", "redis"),
            port=port or int(os.environ.get("REDIS_PORT", 6379)),
            password=os.environ.get("REDIS_PASSWORD"),
            ssl=os.environ.get("REDIS_SSL", "false").lower() == "true",
            decode_responses=True,
        )

    # Everything the two Flink views emit. The sender-side (velocity) and
    # receiver-side (fan-in) field names are disjoint, so both streams HSET into
    # the same account key without clobbering each other.
    ALLOWED_FIELDS = frozenset((
        "tx_count_1h", "total_amount_1h", "avg_amount_1h", "max_amount_1h",
        "distinct_receivers_1h", "distinct_banks_1h", "cross_bank_ratio_1h",
        "tx_count_in_1h", "total_amount_in_1h", "avg_amount_in_1h",
        "distinct_senders_1h", "distinct_sender_banks_1h",
    ))

    # Flink's unbounded aggregate: the account's running money-flow totals. These are four
    # of the model's twenty-seven features — src_outdeg, dst_indeg, src_amt_cum,
    # dst_amt_cum — and by feature_importances_ the four strongest.
    ACCOUNT_STATE_FIELDS = frozenset(("out_degree", "out_amount", "in_degree", "in_amount"))

    @staticmethod
    def _account_key(account_id: str) -> str:
        # Mirrored by model_serving.redis_feature_service.build_account_key.
        return f"fraud:feature:account:{account_id}"

    def write_account_state(self, account_id: str, state: dict):
        """
        Running account totals. Deliberately NO TTL.

        Velocity expires after five minutes because a stale burst is worse than no
        burst, and the next Flink window rebuilds it. Cumulative state is the
        opposite: an account quiet for a week still has forty prior transfers, and
        expiring that would tell the model the account is brand new — which is
        precisely the shape the rules engine treats as suspicious.
        Flink also would not know to rewrite a key it believes it already wrote.

        Redis is configured `volatile-ttl`, so a key with no TTL is never evicted.
        """
        mapping = {k: v for k, v in state.items() if k in self.ACCOUNT_STATE_FIELDS}
        if not mapping:
            raise ValueError(f"no account-state fields in message: {sorted(state)}")

        mapping["updated_at"] = datetime.now(timezone.utc).isoformat()
        self.client.hset(self._account_key(account_id), mapping=mapping)

    def delete_account_state(self, account_id: str):
        """upsert-kafka writes a tombstone (null value) when it retracts a key."""
        self.client.delete(self._account_key(account_id))

    @staticmethod
    def _velocity_key(account_id: str) -> str:
        # Single source of truth for the key — mirrored by
        # model_serving.redis_feature_service.build_velocity_key.
        # `account_id` is the graph node "<bank>_<account>", not a bare account
        # number: account numbers repeat across banks.
        return f"fraud:feature:velocity:{account_id}"

    def write_features(self, account_id: str, features: dict):
        """Write whichever known feature fields this message carries."""
        mapping = {k: v for k, v in features.items() if k in self.ALLOWED_FIELDS}
        if not mapping:
            raise ValueError(f"no known feature fields in message: {sorted(features)}")

        # timezone-aware UTC so model_serving's freshness check
        # (datetime.now(timezone.utc) - fromisoformat(updated_at)) works.
        mapping["updated_at"] = datetime.now(timezone.utc).isoformat()

        key = self._velocity_key(account_id)
        # HSET only touches the named fields: a fan-in write leaves the velocity
        # fields under this key intact, and vice versa.
        self.client.hset(key, mapping=mapping)
        self.client.expire(key, self.VELOCITY_TTL_SECONDS)
