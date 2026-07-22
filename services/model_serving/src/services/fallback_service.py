from datetime import datetime, timezone
from services.model_serving.src.core.config import settings


class StaleFeatureException(Exception):
    """Exception raised when feature data is stale."""
    pass


def validate_feature_freshness(feature_timestamp: datetime) -> None:
    """
    Validate that a feature's timestamp is within the freshness threshold.

    Args:
        feature_timestamp (datetime): Timestamp of the feature in UTC.

    Raises:
        StaleFeatureException: If the feature is older than the configured freshness threshold.
    """
    now = datetime.now(timezone.utc)
    age_seconds = (now - feature_timestamp).total_seconds()

    if age_seconds > settings.FEATURE_FRESHNESS_THRESHOLD_SECONDS:
        raise StaleFeatureException("Feature data is stale")