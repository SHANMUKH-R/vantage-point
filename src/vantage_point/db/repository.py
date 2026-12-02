"""Persistence on a caller-owned transaction; search_chunks is the authorization gate."""

import math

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
    ) -> list[Chunk]:
        """Nearest authorized chunks. ``section`` narrows the search to one section name
        (e.g. "Impact") across every readable document; authorization is unchanged."""
        if k < 1:
            raise ValueError("k must be positive")
        with self.connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(
                """SELECT c.chunk_id, c.doc_id, c.doc_class, c.section,
                          c.line_start, c.line_end, c.text
                   FROM chunks AS c
                   JOIN policies ON policies.doc_class = c.doc_class
                   WHERE policies.allowed_groups && %(groups)s::text[]
                     AND (%(section)s::text IS NULL OR c.section = %(section)s::text)
                   ORDER BY c.embedding <=> %(q)s::vector
                   LIMIT %(k)s""",
                {
                    "groups": user_groups,
                    "q": _vector(query_embedding),
                    "k": k,
                    "section": section,
                },
            ).fetchall()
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
