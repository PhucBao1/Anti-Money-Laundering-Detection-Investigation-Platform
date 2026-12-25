"""
OpenTelemetry distributed tracing setup.

Instruments FastAPI with automatic span creation for every request. Exports to whichever backend
the environment says is there:

    APPLICATIONINSIGHTS_CONNECTION_STRING set  ->  Azure Monitor (Container Apps on Azure)
    otherwise                                  ->  Jaeger via Thrift UDP (local docker-compose)

WHY THIS SWITCH AND NOT TWO CODE PATHS
---------------------------------------
Every service calls the same `setup_tracing(app, service_name=...)` either way — the caller does
not know or care which backend is live. That is what makes moving from local to Azure a config
change (an env var appearing) and not a code change. Get this wrong and it fails SILENTLY: the
`except ImportError: return` below exists because a missing exporter package must not crash the
app on boot, but it also means a broken import here has historically produced zero traces and zero
errors — nobody notices until they go looking for a trace that was never sent. If you add a new
exporter, verify traces actually land somewhere, don't trust the absence of a startup exception.

Usage (in main.py):
    from fincrime_core.observability.tracing import setup_tracing
    setup_tracing(app, service_name="fraud-scoring-api")

Jaeger UI (local): http://localhost:16686
Azure: Application Insights > Transaction search / Application Map.
"""

import logging
import os

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

logger = logging.getLogger(__name__)


def setup_tracing(app, service_name: str = "fraud-scoring-api") -> None:
    """Configure OpenTelemetry tracing and instrument FastAPI. Never raises — tracing is
    observability, not a request-path dependency; a broken exporter must not fail /decide."""
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    except ImportError:
        logger.warning("opentelemetry FastAPI instrumentation not installed; tracing disabled")
        return

    resource = Resource.create({"service.name": service_name})
    provider = TracerProvider(resource=resource)

    connection_string = os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING")
    try:
        if connection_string:
            from azure.monitor.opentelemetry.exporter import AzureMonitorTraceExporter

            exporter = AzureMonitorTraceExporter(connection_string=connection_string)
            logger.info("tracing -> Azure Monitor (%s)", service_name)
        else:
            from opentelemetry.exporter.jaeger.thrift import JaegerExporter

            exporter = JaegerExporter(
                agent_host_name=os.getenv("JAEGER_AGENT_HOST", "jaeger"),
                agent_port=int(os.getenv("JAEGER_AGENT_PORT", "6831")),
            )
            logger.info("tracing -> Jaeger (%s)", service_name)
    except ImportError:
        logger.warning("no tracing exporter package installed; tracing disabled")
        return

    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    FastAPIInstrumentor.instrument_app(app)


def get_tracer(name: str = "fraud-scoring-api"):
    """Return a tracer for manual span creation."""
    return trace.get_tracer(name)
