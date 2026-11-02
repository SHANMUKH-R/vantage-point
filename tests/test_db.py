import os

import psycopg


def test_pgvector_extension_present() -> None:
    url = os.environ.get("DATABASE_URL", "postgresql://vp:vp@localhost:5432/vp")
    with psycopg.connect(url) as conn:
        row = conn.execute(
            "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
        ).fetchone()
    assert row is not None, "pgvector extension not installed"
