"""Structured application events in logfmt, on the ``vantage_point`` logger."""

from __future__ import annotations

import logging
import os
from typing import Any

LOGGER_NAME = "vantage_point"
_FORBIDDEN_FIELDS = {"question", "text", "answer", "query", "evidence", "ip", "address"}


def configure_logging(level: str | None = None) -> logging.Logger:
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel((level or os.environ.get("LOG_LEVEL") or "INFO").upper())
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    logger.propagate = False
    return logger


def _format(value: Any) -> str:
    text = str(value)
    if text == "" or any(ch.isspace() for ch in text) or '"' in text:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return text


def event(logger: logging.Logger, level: str, name: str, **fields: Any) -> None:
    """``event=name key=value ...``. Refuses fields that could carry user content."""
    forbidden = _FORBIDDEN_FIELDS & set(fields)
    if forbidden:
        raise ValueError(f"event fields must not carry user content: {sorted(forbidden)}")
    parts = [f"event={name}"] + [f"{k}={_format(v)}" for k, v in fields.items() if v is not None]
    logger.log(logging.getLevelName(level.upper()), " ".join(parts))
