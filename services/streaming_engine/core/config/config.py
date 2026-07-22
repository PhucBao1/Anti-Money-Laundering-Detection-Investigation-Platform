from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    KAFKA_BROKERS: str = "broker:29092"

    # Must match the 'topic' option in core/sql/sink/*.sql — the SQL is what
    # actually creates them; these names existed only to disagree with it.
    RAW_TOPIC: str = "transactions.raw"
    VELOCITY_TOPIC: str = "fraud.velocity.features"
    FANIN_TOPIC: str = "fraud.fanin.features"
    VELOCITY_ALERT_TOPIC: str = "fraud.alerts.velocity"
    # The scoring API's audit trail. A different stream entirely; the two used to
    # be named `fraud.alerts` and `fraud_alerts`.
    AUDIT_TOPIC: str = "fraud.decisions.audit"

    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379

    CHECKPOINT_INTERVAL_MS: int = 60000

    #class Config:
        #env_file = ".env"


settings = Settings()