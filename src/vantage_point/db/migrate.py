"""Apply ``db/init/*.sql`` to ``DATABASE_URL`` in order, and optionally ingest an empty corpus.

Every statement in those files is idempotent (``CREATE ... IF NOT EXISTS``), so this runs on
every container start; a broken statement stops the deploy, which is what we want.

    uv run python -m vantage_point.db.migrate                  # schema only
    uv run python -m vantage_point.db.migrate --ingest-if-empty  # plus the corpus, once
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import psycopg

from vantage_point.appconfig import AppConfig

ROOT = Path(__file__).resolve().parents[3]
INIT_DIR = ROOT / "db" / "init"


def apply_schema(connection: psycopg.Connection, init_dir: Path = INIT_DIR) -> list[str]:
    applied = []
    for path in sorted(init_dir.glob("*.sql")):
        connection.execute(path.read_text(encoding="utf-8"))
        applied.append(path.name)
    connection.commit()
    return applied


def chunk_count(connection: psycopg.Connection) -> int:
    row = connection.execute("SELECT count(*) FROM chunks").fetchone()
    return int(row[0]) if row else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ingest-if-empty", action="store_true")
    args = parser.parse_args(argv)
    config = AppConfig()
    with psycopg.connect(str(config.database_url)) as connection:
        applied = apply_schema(connection)
        print(f"schema: applied {', '.join(applied)}", file=sys.stderr)
        if args.ingest_if_empty:
            existing = chunk_count(connection)
            if existing:
                print(f"corpus: {existing} chunks already present", file=sys.stderr)
            else:
                from vantage_point.db.repository import Repository
                from vantage_point.ingest.service import ingest_corpus

                result = ingest_corpus(config.data_dir, Repository(connection))
                connection.commit()
                print(f"corpus: ingested {result.model_dump()}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
