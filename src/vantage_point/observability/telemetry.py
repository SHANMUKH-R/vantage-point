"""OTLP export, installed only when ``OTEL_ENABLED`` is true.

Reads the standard variables: ``OTEL_EXPORTER_OTLP_ENDPOINT`` (a collector, or a Grafana
Cloud gateway ending in ``/otlp``), ``OTEL_EXPORTER_OTLP_HEADERS`` (``Authorization=Basic …``,
unquoted) and ``OTEL_SERVICE_NAME`` (default ``vantage-point``). Metrics export every 15 s,
logs from the ``vantage_point`` logger are batched, and FastAPI request spans/metrics come from
the instrumentation package.
"""

from __future__ import annotations

import logging
import os

from fastapi import FastAPI

from vantage_point.observability.logs import LOGGER_NAME, configure_logging

SERVICE_NAME = "vantage-point"


def switched_on(environ: dict | None = None) -> bool:
    env = os.environ if environ is None else environ
    return (env.get("OTEL_ENABLED") or "").strip().lower() in {"1", "true", "yes", "on"}


def start_telemetry(app: FastAPI) -> None:
    """Install metric and log providers and instrument the app. Imports stay inside so the
    SDK is loaded only when export is wanted."""
    from opentelemetry import metrics
    from opentelemetry._logs import set_logger_provider
    from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
    from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource

    os.environ.setdefault("OTEL_SERVICE_NAME", SERVICE_NAME)
    resource = Resource.create({"service.name": os.environ["OTEL_SERVICE_NAME"]})
    interval = int(os.environ.get("OTEL_METRIC_EXPORT_INTERVAL") or 15_000)

    reader = PeriodicExportingMetricReader(OTLPMetricExporter(), export_interval_millis=interval)
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))

    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter()))
    set_logger_provider(logger_provider)
    configure_logging().addHandler(
        LoggingHandler(level=logging.INFO, logger_provider=logger_provider)
    )

    FastAPIInstrumentor.instrument_app(app, excluded_urls="health")
    logging.getLogger(LOGGER_NAME).info("event=telemetry_started")
