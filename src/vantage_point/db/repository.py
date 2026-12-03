"""Persistence on a caller-owned transaction; search_chunks is the authorization gate."""

import math
from datetime import date

from psycopg import Connection
from psycopg.rows import dict_row

from vantage_point.contracts import Chunk, Document, Policy, User
from vantage_point.ingest.embed import EMBEDDING_DIM


def _vector(values: list[float]) -> str:
    if len(values) != EMBEDDING_DIM or not all(math.isfinite(v) for v in values):
        raise ValueError(f"Expected {EMBEDDING_DIM} finite embedding values")
    if not any(values):
        raise ValueError("Cosine search requires a nonzero embedding")
    # Bind as text and cast in SQL; no pgvector Python adapter is required.
    return "[" + ",".join(str(float(v)) for v in values) + "]"


class Repository:
    """Methods never commit; the connection context commits or rolls back the whole operation."""

    def __init__(self, connection: Connection) -> None:
        self.connection = connection

    def upsert_user(self, user: User) -> None:
        self.connection.execute(
            """INSERT INTO users (id, name, persona, groups)
               VALUES (%(id)s, %(name)s, %(persona)s, %(groups)s)
               ON CONFLICT (id) DO UPDATE SET
                   name = EXCLUDED.name, persona = EXCLUDED.persona, groups = EXCLUDED.groups""",
            user.model_dump(mode="json"),
        )

    def upsert_policy(self, policy: Policy) -> None:
        self.connection.execute(
            """INSERT INTO policies (doc_class, allowed_groups)
               VALUES (%(doc_class)s, %(allowed_groups)s)
               ON CONFLICT (doc_class) DO UPDATE SET allowed_groups = EXCLUDED.allowed_groups""",
            policy.model_dump(),
        )

    def upsert_document(self, document: Document) -> None:
        self.connection.execute(
            """INSERT INTO documents (doc_id, title, date, doc_class, team, severity, path)
               VALUES (%(doc_id)s, %(title)s, %(date)s, %(doc_class)s,
                       %(team)s, %(severity)s, %(path)s)
               ON CONFLICT (doc_id) DO UPDATE SET
                   title = EXCLUDED.title, date = EXCLUDED.date, doc_class = EXCLUDED.doc_class,
                   team = EXCLUDED.team, severity = EXCLUDED.severity, path = EXCLUDED.path""",
            document.model_dump(),
        )

    def insert_chunks(self, chunks: list[Chunk], embeddings: list[list[float]]) -> None:
        if len(chunks) != len(embeddings):
            raise ValueError("Each chunk must have exactly one embedding")
        rows = [
            {**chunk.model_dump(mode="json"), "embedding": _vector(embedding)}
            for chunk, embedding in zip(chunks, embeddings, strict=True)
        ]
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO chunks
                       (chunk_id, doc_id, doc_class, section, line_start, line_end, text, embedding)
                   VALUES (%(chunk_id)s, %(doc_id)s, %(doc_class)s, %(section)s,
                           %(line_start)s, %(line_end)s, %(text)s, %(embedding)s::vector)
                   ON CONFLICT (chunk_id) DO UPDATE SET
                       doc_id = EXCLUDED.doc_id, doc_class = EXCLUDED.doc_class,
                       section = EXCLUDED.section, line_start = EXCLUDED.line_start,
                       line_end = EXCLUDED.line_end, text = EXCLUDED.text,
                       embedding = EXCLUDED.embedding""",
                rows,
            )

    def get_user(self, user_id: str) -> User | None:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                "SELECT id, name, persona, groups FROM users WHERE id = %s", (user_id,)
            ).fetchone()
        return User.model_validate(row) if row is not None else None

    def search_chunks(
        self,
        user_groups: list[str],
        query_embedding: list[float],
        k: int,
        *,
        section: str | None = None,
        query_text: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        severity: str | None = None,
        team: str | None = None,
    ) -> list[Chunk]:
        """Nearest authorized chunks.

        With ``query_text`` the ranking is hybrid: the vector order and a full-text order
        (``websearch_to_tsquery`` over the generated ``tsv`` column) are fused with reciprocal
        rank fusion, so exact identifiers and config keys count as much as meaning. Without it
        the ranking is vector-only. ``section`` and the document filters narrow the candidate
        set; authorization is the same policy join in every branch, applied before ranking.
        """
        if k < 1:
            raise ValueError("k must be positive")
        params = {
            "groups": user_groups,
            "q": _vector(query_embedding),
            "k": k,
            "section": section,
            "date_from": date_from,
            "date_to": date_to,
            "severity": severity,
            "team": team,
            "text": query_text,
            "pool": max(k * 4, 20),
        }
        authorized = """
            SELECT c.chunk_id, c.doc_id, c.doc_class, c.section,
                   c.line_start, c.line_end, c.text, c.embedding, c.tsv
            FROM chunks AS c
            JOIN policies ON policies.doc_class = c.doc_class
            JOIN documents AS d ON d.doc_id = c.doc_id AND d.doc_class = c.doc_class
            WHERE policies.allowed_groups && %(groups)s::text[]
              AND (%(section)s::text IS NULL OR c.section = %(section)s::text)
              AND (%(date_from)s::date IS NULL OR d.date >= %(date_from)s::date)
              AND (%(date_to)s::date IS NULL OR d.date <= %(date_to)s::date)
              AND (%(severity)s::text IS NULL OR d.severity = %(severity)s::text)
              AND (%(team)s::text IS NULL OR d.team = %(team)s::text)
        """
        if not query_text:
            sql = f"""
                WITH authorized AS ({authorized})
                SELECT chunk_id, doc_id, doc_class, section, line_start, line_end, text
                FROM authorized
                ORDER BY embedding <=> %(q)s::vector
                LIMIT %(k)s"""
        else:
            sql = f"""
                WITH authorized AS ({authorized}),
                vec AS (
                    SELECT chunk_id, row_number() OVER (ORDER BY embedding <=> %(q)s::vector) AS r
                    FROM authorized ORDER BY embedding <=> %(q)s::vector LIMIT %(pool)s
                ),
                kw AS (
                    SELECT chunk_id, row_number() OVER (
                        ORDER BY ts_rank_cd(tsv, websearch_to_tsquery('english', %(text)s)) DESC
                    ) AS r
                    FROM authorized
                    WHERE tsv @@ websearch_to_tsquery('english', %(text)s)
                    LIMIT %(pool)s
                )
                SELECT a.chunk_id, a.doc_id, a.doc_class, a.section, a.line_start, a.line_end,
                       a.text
                FROM authorized AS a
                LEFT JOIN vec ON vec.chunk_id = a.chunk_id
                LEFT JOIN kw ON kw.chunk_id = a.chunk_id
                WHERE vec.r IS NOT NULL OR kw.r IS NOT NULL
                ORDER BY COALESCE(1.0 / (60 + vec.r), 0) + COALESCE(1.0 / (60 + kw.r), 0) DESC,
                         vec.r NULLS LAST, a.chunk_id
                LIMIT %(k)s"""
        with self.connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(sql, params).fetchall()
        return [Chunk.model_validate(row) for row in rows]

    def list_documents(self, user_groups: list[str]) -> list[Document]:
        """Documents the user may read: the same policy join as search_chunks, deny by default."""
        with self.connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(
                """SELECT d.doc_id, d.title, d.date, d.doc_class, d.team, d.severity, d.path
                   FROM documents AS d
                   JOIN policies ON policies.doc_class = d.doc_class
                   WHERE policies.allowed_groups && %(groups)s::text[]
                   ORDER BY d.date, d.doc_id""",
                {"groups": user_groups},
            ).fetchall()
        return [Document.model_validate(row) for row in rows]

    def get_sections(
        self, user_groups: list[str], doc_id: str, sections: list[str] | None = None
    ) -> list[Chunk]:
        """Chunks of one document, in file order, if the user may read it. Unauthorized or
        unknown documents yield [] and are indistinguishable."""
        with self.connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(
                """SELECT c.chunk_id, c.doc_id, c.doc_class, c.section,
                          c.line_start, c.line_end, c.text
                   FROM chunks AS c
                   JOIN policies ON policies.doc_class = c.doc_class
                   WHERE c.doc_id = %(doc_id)s
                     AND policies.allowed_groups && %(groups)s::text[]
                     AND (%(sections)s::text[] IS NULL OR c.section = ANY(%(sections)s::text[]))
                   ORDER BY c.line_start""",
                {"doc_id": doc_id, "groups": user_groups, "sections": sections},
            ).fetchall()
        return [Chunk.model_validate(row) for row in rows]

    def list_users(self) -> list[User]:
        """The accounts the demo can act as. Not an authorization surface: persona and groups
        are public demo metadata, and every read still goes through the policy join."""
        with self.connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(
                "SELECT id, name, persona, groups FROM users ORDER BY id"
            ).fetchall()
        return [User.model_validate(row) for row in rows]

    def get_chunk(self, user_groups: list[str], chunk_id: str) -> tuple[Document, Chunk] | None:
        """One cited section with its document, if the user may read it. Unauthorized and
        unknown ids both yield None."""
        with self.connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                """SELECT c.chunk_id, c.doc_id, c.doc_class, c.section, c.line_start, c.line_end,
                          c.text, d.title, d.date, d.team, d.severity, d.path
                   FROM chunks AS c
                   JOIN documents AS d ON d.doc_id = c.doc_id AND d.doc_class = c.doc_class
                   JOIN policies ON policies.doc_class = c.doc_class
                   WHERE c.chunk_id = %(chunk_id)s
                     AND policies.allowed_groups && %(groups)s::text[]""",
                {"chunk_id": chunk_id, "groups": user_groups},
            ).fetchone()
        if row is None:
            return None
        document = Document(
            doc_id=row["doc_id"],
            title=row["title"],
            date=row["date"],
            doc_class=row["doc_class"],
            team=row["team"],
            severity=row["severity"],
            path=row["path"],
        )
        chunk = Chunk.model_validate({k: row[k] for k in Chunk.model_fields})
        return document, chunk
