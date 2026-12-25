"""The streaming rules in force. They describe shapes of behaviour the model may never have seen.

The rule set lives in Redis, written by the investigation API when a manager's change is approved.
See fincrime_core.rules.
"""
from __future__ import annotations

import logging
import threading
import time

from fincrime_core.rules import ACTIVE_KEY, BUILT_IN, PublishedRules, RuleHit
from model_serving.core.metrics import RULES_RELOAD_FAILURES, RULES_VERSION
from model_serving.core.redis_client import redis_client

logger = logging.getLogger(__name__)

__all__ = ["RuleHit", "current_rules", "evaluate_rules", "reload"]

RELOAD_SECONDS = 15

_current = PublishedRules(version=0, rules=BUILT_IN)
_checked_at = float("-inf")
_reloading = threading.Lock()


def current_rules() -> PublishedRules:
    """Return the rules in force, looking for a new version every RELOAD_SECONDS.

    The look happens on another thread, so a slow store never delays a payment. Whatever goes
    wrong with it, scoring keeps the last version it read. Version 0 is the built-in set, used
    until the first one is read.
    """
    global _checked_at
    if time.monotonic() - _checked_at >= RELOAD_SECONDS and _reloading.acquire(blocking=False):
        _checked_at = time.monotonic()
        threading.Thread(target=_reload_and_release, daemon=True).start()
    return _current


def _reload_and_release() -> None:
    try:
        reload()
    finally:
        _reloading.release()


def reload() -> None:
    """Read the published rules once. Never raises."""
    global _current
    try:
        document = redis_client.get(ACTIVE_KEY)
        if document is None:
            return
        published = PublishedRules.model_validate_json(document)
    except Exception:
        RULES_RELOAD_FAILURES.inc()
        logger.warning("keeping rules version %d", _current.version, exc_info=True)
        return
    if published.version != _current.version:
        logger.info("rules version %d -> %d", _current.version, published.version)
    _current = published
    RULES_VERSION.set(published.version)


def evaluate_rules(transaction, model_features: dict, velocity_features: dict,
                   published: PublishedRules | None = None) -> tuple[float, list[RuleHit]]:
    """Return the rule score, 0 to 1, and the hits that add up to it."""
    published = published or current_rules()
    return published.rules.evaluate(transaction, model_features, velocity_features)
