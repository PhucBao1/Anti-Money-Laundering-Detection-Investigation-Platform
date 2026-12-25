from prometheus_client import Counter, Gauge, Histogram

# ==========================================
# REQUESTS
# ==========================================

REQUEST_COUNT = Counter(
    "fraud_requests_total",
    "Total fraud requests"
)

BLOCKED_TRANSACTIONS = Counter(
    "blocked_transactions_total",
    "Blocked transactions"
)

# ==========================================
# LATENCY
# ==========================================

# Both histograms measure in MILLISECONDS (see the metric names) but were left on
# prometheus_client's library default buckets, which are (.005, .01, .025, ..., 10.0) — tuned for
# a SECONDS-scaled metric (5ms to 10s). Applied to a milliseconds metric that is 1000x too narrow:
# real inference latency (~40ms mean) and feature-fetch latency (~8ms mean, real tail past 10ms)
# both landed entirely in the final `+Inf` bucket. Every request looked identical to Prometheus,
# so p50/p95/p99 were never computable — found live, curling these in production after a load
# test showed 100% of observations in one bucket. Buckets below are explicit and ms-scaled.
INFERENCE_LATENCY = Histogram(
    "fraud_inference_latency_ms",
    "Fraud inference latency",
    buckets=(5, 10, 20, 30, 50, 75, 100, 150, 200, 300, 500, 750, 1000, 2500, 5000, 10000),
)

FEATURE_FETCH_LATENCY = Histogram(
    "feature_fetch_latency_ms",
    "Feature fetch latency",
    buckets=(1, 2, 3, 5, 7, 10, 15, 20, 30, 50, 75, 100, 200, 500, 1000),
)

# ==========================================
# REDIS
# ==========================================

REDIS_ERRORS = Counter(
    "redis_errors_total",
    "Redis errors"
)

REDIS_TIMEOUTS = Counter(
    "redis_timeouts_total",
    "Redis timeouts"
)

REDIS_HITS = Counter(
    "redis_hits_total",
    "Redis cache hits"
)

REDIS_MISSES = Counter(
    "redis_misses_total",
    "Redis cache misses"
)

# ==========================================
# GNN EMBEDDINGS
# ==========================================
# The miss rate is the ONLY signal that the nightly materialisation stopped running.
#
# A missing embedding is not an error: the head falls back to the zero vector, which is what
# the network was trained to see for an account absent from the training graph. So the request
# succeeds, the latency is normal, no exception is raised, and the /decide response looks
# exactly the same. The GNN just silently stops contributing — which is indistinguishable, from
# outside, from a GNN that has nothing to say.
#
# A healthy platform sits at a few percent (genuinely new accounts). If this ratio walks up to
# 90%, the batch job is dead and the best model on the platform is switched off. Alert on it.

GNN_EMBEDDING_HITS = Counter(
    "gnn_embedding_hits_total",
    "Node embeddings found in the online store"
)

GNN_EMBEDDING_MISSES = Counter(
    "gnn_embedding_misses_total",
    "Node embeddings absent from the online store (cold account, or a dead batch job)"
)

# ==========================================
# FEATURE FRESHNESS
# ==========================================

FEATURE_FRESHNESS_SECONDS = Gauge(
    "feature_freshness_seconds",
    "Feature freshness"
)

STALE_FEATURES = Counter(
    "stale_features_total",
    "Stale feature count"
)

FEAST_REQUESTS = Counter(
    "feast_requests_total",
    "Total Feast requests"
)

FEAST_ERRORS = Counter(
    "feast_errors_total",
    "Total Feast errors"
)

# The decision still ships when its audit event is lost, because an audit outage must not stop
# payments. Any nonzero rate is a hole in the compliance record: alert on it.
AUDIT_PUBLISH_FAILURES = Counter(
    "fraud_audit_publish_failures_total",
    "Decisions whose audit event reached neither the outbox nor Kafka",
)

AUDIT_OUTBOX_PENDING = Gauge(
    "fraud_audit_outbox_pending",
    "Audit events waiting for Kafka to acknowledge them",
)

EXPLANATION_FAILURES = Counter(
    "fraud_explanation_failures_total",
    "Decisions shipped without SHAP contributions because the explainer failed",
)

MISSING_FEATURES = Counter(
    "fraud_missing_features_total",
    "Decisions scored with zeros because a feature store could not be read",
    ["feature"],
)

RULES_VERSION = Gauge(
    "rules_version",
    "Version of the rule set in force. 0 is the built-in one"
)

RULES_RELOAD_FAILURES = Counter(
    "rules_reload_failures_total",
    "Times the published rules could not be read, so the last version stayed"
)
