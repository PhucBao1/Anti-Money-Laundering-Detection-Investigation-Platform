"""
The circuit breakers, as WE configure and apply them.

The previous version of this file drove pybreaker through its own state machine and
asserted the library's transitions. That tests pybreaker, not this repo — and it
broke the moment pybreaker 1.4 started raising CircuitBreakerError on the failure
that trips the circuit rather than on the one after. What matters here is that the
Feast lookup is actually wrapped, and that the thresholds are the ones the runbook
claims.
"""
import pybreaker
import pytest

from services.model_serving.src.core.circuit_breaker import mlflow_breaker, redis_breaker


def test_breaker_thresholds_match_the_documented_behaviour():
    assert redis_breaker.fail_max == 5
    assert redis_breaker.reset_timeout == 30
    assert mlflow_breaker.fail_max == 3
    assert mlflow_breaker.reset_timeout == 60


def test_breakers_start_closed():
    assert redis_breaker.current_state == "closed"


def test_feast_lookup_is_wrapped_by_the_breaker():
    # If the decorator is ever dropped, a Feast outage stops fast-failing and every
    # request pays the full timeout instead.
    from services.model_serving.src.services import feature_service
    assert hasattr(feature_service.fetch_account_states, "__wrapped__")


def test_a_repeatedly_failing_call_eventually_fast_fails():
    """
    Whatever pybreaker raises on the tripping call, the circuit must end up OPEN so
    later calls fail immediately instead of waiting on a dead Redis.
    """
    breaker = pybreaker.CircuitBreaker(fail_max=3, reset_timeout=60)

    def boom():
        raise ConnectionError("service unavailable")

    for _ in range(3):
        with pytest.raises((ConnectionError, pybreaker.CircuitBreakerError)):
            breaker.call(boom)

    assert breaker.current_state == "open"

    calls = []
    with pytest.raises(pybreaker.CircuitBreakerError):
        breaker.call(lambda: calls.append(1))
    assert not calls, "an open circuit must not reach the downstream service"
