"""The Iceberg catalog, opened from plain Python. Spark jobs use pipelines/spark/session.py."""
from __future__ import annotations

import os


def open_catalog(request_timeout_seconds: int = 300):
    """Connect to the JDBC catalog Spark and Flink write to.

    Hosts default to the ports compose publishes. Credentials have no default: a missing one
    raises KeyError.
    """
    from pyiceberg.catalog.sql import SqlCatalog

    return SqlCatalog("lakehouse", **{
        "uri": os.environ["ICEBERG_PY_URI"],
        "warehouse": os.getenv("ICEBERG_WAREHOUSE", "s3a://warehouse/"),
        "s3.endpoint": os.getenv("S3_ENDPOINT_HOST", "http://localhost:8333"),
        "s3.access-key-id": os.environ["AWS_ACCESS_KEY_ID"],
        "s3.secret-access-key": os.environ["AWS_SECRET_ACCESS_KEY"],
        "s3.region": os.getenv("AWS_REGION", "us-east-1"),
        "s3.connect-timeout": "60",
        "s3.request-timeout": str(request_timeout_seconds),
    })
