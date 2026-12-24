from prometheus_client import Counter, Gauge


REQUEST_COUNTER = Counter(
    "api_requests_total",
    "Total number of ingestion API requests"
)


DLQ_ERROR_COUNTER = Counter(
    "kafka_dlq_errors_total",
    "Total number of DLQ fallback events"
)


KAFKA_STATUS_GAUGE = Gauge(
    "kafka_connection_status",
    "Kafka connection status"
)