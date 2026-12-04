#!/bin/sh
# Container entry point: apply the schema (idempotent), ingest the corpus if the database is
# empty, then serve. `set -e` makes a failed migration stop the deploy. The venv is on PATH.
set -e
python -m vantage_point.db.migrate --ingest-if-empty
exec uvicorn vantage_point.main:app --host 0.0.0.0 --port "${PORT:-8000}"
