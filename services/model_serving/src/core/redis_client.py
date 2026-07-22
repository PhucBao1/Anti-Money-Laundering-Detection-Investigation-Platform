import os
import redis

from redis.retry import Retry
from redis.backoff import ExponentialBackoff

from services.model_serving.src.core.logging import logger

REDIS_HOST = os.getenv("REDIS_HOST", "redis")
REDIS_PORT = int(os.getenv("REDIS_PORT", 6379))
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "")
REDIS_SSL = os.getenv("REDIS_SSL", "false").lower() == "true"

_connection_class = redis.SSLConnection if REDIS_SSL else redis.Connection

pool = redis.ConnectionPool(
    connection_class=_connection_class,
    host=REDIS_HOST,
    port=REDIS_PORT,
    password=REDIS_PASSWORD,
    decode_responses=True,
    max_connections=200,
    socket_timeout=2,
    socket_connect_timeout=2,
    health_check_interval=30,
)

redis_client = redis.Redis(
    connection_pool=pool,
    retry=Retry(
        ExponentialBackoff(),
        retries=3
    ),
    retry_on_timeout=True,
)

# A SECOND pool, because the first one lies to bytes.
#
# `decode_responses=True` runs every reply through `.decode()`. That is right for the feature
# hashes — they are numbers written as text — and it is destructive for the GNN embeddings,
# which are 32 raw float32 (128 bytes) and contain arbitrary byte values. Reading them through
# the decoding client either raises UnicodeDecodeError or, worse, silently mangles them.
#
# The alternative was base64, which would keep one pool at the cost of inflating every
# embedding by a third and decoding it on the hot path. Two pools is cheaper and does not
# pretend that binary data is text.
binary_pool = redis.ConnectionPool(
    connection_class=_connection_class,
    host=REDIS_HOST,
    port=REDIS_PORT,
    password=REDIS_PASSWORD,
    decode_responses=False,
    max_connections=50,
    socket_timeout=2,
    socket_connect_timeout=2,
    health_check_interval=30,
)

redis_binary_client = redis.Redis(
    connection_pool=binary_pool,
    retry=Retry(ExponentialBackoff(), retries=3),
    retry_on_timeout=True,
)

try:
    redis_client.ping()
    logger.info("Redis connected")
except Exception as e:
    logger.error(f"Redis connection failed: {e}")