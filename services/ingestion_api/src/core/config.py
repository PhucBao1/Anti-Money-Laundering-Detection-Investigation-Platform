from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    APP_NAME: str = "fraud-ingestion-api"
    APP_VERSION: str = "1.0.0"

    # Set via env var API_KEY=<secret> in docker-compose / .env
    API_KEY: str = "fraud-detection-secret-key"

    KAFKA_BROKERS: str = "broker:29092"
    KAFKA_TOPIC: str = "transactions.raw"
    KAFKA_SECURITY_PROTOCOL: str = "PLAINTEXT"
    KAFKA_SASL_PASSWORD: str = ""

    SCHEMA_REGISTRY_URL: str = "http://localhost:8081"

    DLQ_FILE_PATH: str = "data/dlq_transactions.jsonl"


settings = Settings()