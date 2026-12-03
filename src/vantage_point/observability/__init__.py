"""Metrics and logs, exported over OTLP only when ``OTEL_ENABLED=true``.

Rule: no log line and no metric label ever carries a question, an answer, evidence text or a
visitor address. ``tests/test_observability.py`` enforces it.
"""
