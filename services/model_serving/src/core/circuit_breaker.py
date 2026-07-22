from pybreaker import CircuitBreaker

# Wraps Feast/Redis feature fetches.
# CLOSED → (5 failures) → OPEN (fast-fail 30s) → HALF-OPEN (retry once) → CLOSED
redis_breaker = CircuitBreaker(
    fail_max=5,
    reset_timeout=30,
    name="redis_feature_breaker",
)

# Wraps MLflow registry calls (model version lookups).
mlflow_breaker = CircuitBreaker(
    fail_max=3,
    reset_timeout=60,
    name="mlflow_model_breaker",
)
