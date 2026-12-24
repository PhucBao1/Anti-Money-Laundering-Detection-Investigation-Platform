from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    APP_NAME: str = "fraud-ingestion-api"
    APP_VERSION: str = "1.0.0"

    # No default: a service without a key must not start.
    API_KEY: str = Field(min_length=16)

    KAFKA_BROKERS: str = "broker:29092"
    KAFKA_TOPIC: str = "transactions.raw"
    KAFKA_SECURITY_PROTOCOL: str = "PLAINTEXT"
    KAFKA_SASL_PASSWORD: str = ""

    SCHEMA_REGISTRY_URL: str = "http://localhost:8081"

    DLQ_FILE_PATH: str = "data/dlq_transactions.jsonl"


settings = Settings()
