from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "fraud-model-serving"
    API_PREFIX: str = "/api/v1"
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: str = ""


    # =====================================================
    # FEAST
    # =====================================================
    
    FEAST_REPO_PATH: str = "ml/feature_repo"
    
    # =====================================================
    # MLFLOW
    # =====================================================
    
    MLFLOW_TRACKING_URI: str = "http://mlflow:5000"

    MODEL_NAME: str = "aml_lgbm"

    MODEL_STAGE: str = "Production"

    # "registry" serves whatever the retrain DAG last promoted to MODEL_STAGE — the
    # loop that, until now, ended in a registry nobody read. "file" is for local work
    # and the notebook; it is validated identically, and there is no silent fallback
    # between the two (see services/model_registry.py).
    MODEL_SOURCE: str = "registry"

    AML_MODEL_PATH: str = "artifacts/aml_lgbm.pkl"

    # =====================================================
    # THRESHOLDS
    # =====================================================
    # There is deliberately NO floor here any more, and that is the point.
    #
    # A floor made sense while the threshold was a probability: a degenerate bundle could
    # ship a threshold of ~0 and block the whole platform. But every floor this service
    # has carried ended up BECOMING the operating point — 0.02 silently overrode a fitted
    # 0.0138, and the fix (0.001) was a guess against a different model's base rate. A
    # constant cannot know what a threshold should be; only the model's own validation can.
    #
    # What replaced it is a check the bundle can actually answer. The bundle ships the
    # margin's distribution on VAL, so `MarginRanker.block_rate(threshold)` says exactly
    # what fraction of traffic the threshold stops — and model_registry.validate() refuses
    # to serve a bundle whose answer is 0% (blocks nothing) or above BLOCK_RATE_CEILING
    # (blocks the business). That is the guard the floor was pretending to be.
    BLOCK_RATE_CEILING: float = 0.05

    # REVIEW is A SLICE OF TRAFFIC below the block line — because the decision scale is now a
    # percentile, this dial finally means something an analyst team can plan a day around.
    #
    # 0.005 = "and the next 0.5% of traffic after the block line". Against 31.9M transactions
    # that is a queue you can size, staff, and hold someone to.
    #
    # The two dials this replaced could not be reasoned about at all. REVIEW_FRACTION took 25%
    # of a probability, which is meaningful only because 0 is a real origin for probabilities.
    # Then REVIEW_MARGIN_GAP took 4.0 logits, which is not — a margin is an interval scale, so
    # "4 below" is a different amount of traffic at every point on the distribution, and
    # nobody could say how many alerts either setting produced without scoring the dataset.
    REVIEW_BAND: float = 0.005

    # Rules alone can escalate to REVIEW at or above this score, never to BLOCK. Under
    # the old blend, RULE_WEIGHT (0.2) sat BELOW REVIEW_THRESHOLD (0.23), so a rule
    # score of 1.0 could not raise a single alert on its own — the rules engine was
    # arithmetically incapable of saying anything the model had not already said.
    RULE_ALERT_THRESHOLD: float = 0.80

    # =====================================================
    # FEATURE FRESHNESS
    # =====================================================
    
    FEATURE_FRESHNESS_THRESHOLD_SECONDS: int = 300

    # =====================================================
    # KAFKA
    # =====================================================

    # No default: a service without a key must not start.
    API_KEY: str = Field(min_length=16)

    KAFKA_BOOTSTRAP_SERVERS: str = "broker:29092"
    KAFKA_SECURITY_PROTOCOL: str = "PLAINTEXT"
    KAFKA_SASL_PASSWORD: str = ""

    AUDIT_TOPIC: str = "fraud.decisions.audit"
    # Must be on a persistent volume, or a replaced container loses unsent events.
    AUDIT_OUTBOX_PATH: str = "data/audit_outbox.db"

    
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


# Instantiate settings
settings = Settings()
