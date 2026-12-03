"""Integration tests against DATABASE_URL, isolated from application tables."""

import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg_pool import ConnectionPool

from vantage_point import agent
from vantage_point.appconfig import AppConfig
from vantage_point.contracts import Chunk, Document, Policy, User
from vantage_point.db.repository import Repository
from vantage_point.dependency_injectors import get_db_pool
from vantage_point.ingest import embed
from vantage_point.main import create_app

ROOT = Path(__file__).resolve().parent.parent
QUERY_VECTOR = [1.0] + [0.0] * 383


@pytest.fixture
def db_pool():
    url = os.environ.get("DATABASE_URL", "postgresql://vp:vp@localhost:5432/vp")
    schema = f"vp_test_{uuid4().hex}"
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        with ConnectionPool(
            url, min_size=0, max_size=2, kwargs={"options": f"-c search_path={schema},public"}
        ) as pool:
            with pool.connection() as connection:
                for path in sorted((ROOT / "db/init").glob("*.sql")):
                    connection.execute(path.read_text())
            yield pool
    finally:
        with psycopg.connect(url, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def repository(db_pool):
    with db_pool.connection() as connection:
        repo = Repository(connection)
        for doc_class, groups, vector in (
            ("public", ["eng", "exec"], [0.8, 0.6] + [0.0] * 382),
            ("internal", ["eng"], [0.6, 0.8] + [0.0] * 382),
            ("finance", ["exec"], QUERY_VECTOR),
            ("denied", [], QUERY_VECTOR),
        ):
            repo.upsert_policy(Policy(doc_class=doc_class, allowed_groups=groups))
            repo.upsert_document(
                Document(
                    doc_id=doc_class,
                    title=doc_class,
                    date="2026-11-01",
                    doc_class=doc_class,
                    path=f"{doc_class}.md",
                )
            )
            repo.insert_chunks(
                [
                    Chunk(
                        chunk_id=f"{doc_class}:body",
                        doc_id=doc_class,
                        doc_class=doc_class,
                        section="Body",
                        line_start=1,
                        line_end=1,
                        text=f"{doc_class} evidence",
                    )
                ],
                [vector],
            )
        yield repo


@pytest.mark.parametrize("groups", [[], ["unknown"], ["eng' OR TRUE --"]])
def test_search_denies_unmatched_groups(repository, groups):
    assert repository.search_chunks(groups, QUERY_VECTOR, 20) == []


@pytest.mark.parametrize(
    "groups, expected", [(["eng"], ["public", "internal"]), (["exec"], ["finance", "public"])]
)
def test_search_returns_only_authorized_classes_in_distance_order(repository, groups, expected):
    chunks = repository.search_chunks(groups, QUERY_VECTOR, 20)
    assert [chunk.doc_class for chunk in chunks] == expected
    assert repository.search_chunks(groups, QUERY_VECTOR, 1) == chunks[:1]


def test_missing_policy_never_returns_a_chunk(repository):
    # Simulate legacy/orphaned data by dropping only the parent policy FK in this test schema.
    repository.connection.execute("ALTER TABLE documents DROP CONSTRAINT documents_doc_class_fkey")
    repository.connection.execute("DELETE FROM policies WHERE doc_class = 'finance'")
    assert [c.doc_class for c in repository.search_chunks(["exec"], QUERY_VECTOR, 20)] == ["public"]


def test_policy_revocation_applies_to_existing_chunks(repository):
    repository.upsert_policy(Policy(doc_class="internal", allowed_groups=[]))
    assert [c.doc_class for c in repository.search_chunks(["eng"], QUERY_VECTOR, 20)] == ["public"]


def test_chunk_cannot_claim_another_documents_class(repository):
    with pytest.raises(psycopg.errors.ForeignKeyViolation), repository.connection.transaction():
        repository.connection.execute(
            "UPDATE chunks SET doc_class = 'public' WHERE doc_id = 'finance'"
        )


def test_user_upsert_and_lookup(repository):
    assert repository.get_user("missing") is None
    user = User(id="u_test", name="Test", persona="engineer", groups=["eng"])
    repository.upsert_user(user)
    assert repository.get_user(user.id) == user
    user.groups = ["exec"]
    repository.upsert_user(user)
    assert repository.get_user(user.id).groups == ["exec"]


def test_insert_chunks_rejects_count_mismatch(repository):
    with pytest.raises(ValueError, match="exactly one"):
        repository.insert_chunks([], [QUERY_VECTOR])


def test_ask_unknown_user_returns_404(db_pool, monkeypatch):
    def unexpected_agent_call(*args, repository, llm):
        pytest.fail("Unknown users must never reach the agent")

    monkeypatch.setattr(agent, "answer", unexpected_agent_call)
    config = AppConfig(_env_file=None, database_url=db_pool.conninfo)
    app = create_app(config)
    app.dependency_overrides[get_db_pool] = lambda: db_pool
    with TestClient(app) as client:
        response = client.post("/ask", json={"user_id": "missing", "question": "Anything?"})
    assert response.status_code == 404
    assert response.json() == {"detail": "Unknown user"}


def test_ingest_is_repeatable_and_rolls_back_on_embedding_failure(db_pool, monkeypatch):
    monkeypatch.setattr(embed, "embed_texts", lambda texts: [QUERY_VECTOR for _ in texts])
    config = AppConfig(_env_file=None, database_url=db_pool.conninfo, data_dir=ROOT / "data")
    app = create_app(config)
    app.dependency_overrides[get_db_pool] = lambda: db_pool
    with TestClient(app) as client:
        for _ in range(2):
            response = client.post("/ingest")
            assert response.status_code == 200
            assert response.json() == {"users": 3, "policies": 4, "documents": 14, "chunks": 74}
        with db_pool.connection() as connection:
            assert connection.execute("SELECT count(*) FROM chunks").fetchone()[0] == 74
            connection.execute("UPDATE users SET name = 'Before failed ingestion'")

        def fail_embedding(texts):
            raise RuntimeError("Embedding failed")

        monkeypatch.setattr(embed, "embed_texts", fail_embedding)
        with pytest.raises(RuntimeError, match="Embedding failed"):
            client.post("/ingest")
    with db_pool.connection() as connection:
        assert connection.execute("SELECT DISTINCT name FROM users").fetchall() == [
            ("Before failed ingestion",)
        ]


@pytest.mark.parametrize(
    "groups, expected",
    [(["eng"], ["internal", "public"]), (["exec"], ["finance", "public"]), ([], [])],
)
def test_list_documents_uses_the_same_policy_gate(repository, groups, expected):
    assert sorted(d.doc_id for d in repository.list_documents(groups)) == sorted(expected)


def test_get_sections_denies_unauthorized_and_unknown_documents_alike(repository):
    assert repository.get_sections(["eng"], "finance") == []
    assert repository.get_sections(["eng"], "INC-9999") == []
    assert [c.chunk_id for c in repository.get_sections(["exec"], "finance")] == ["finance:body"]
    assert repository.get_sections(["exec"], "finance", ["Summary"]) == []
    assert len(repository.get_sections(["exec"], "finance", ["Body"])) == 1


def test_search_section_filter_keeps_the_authorization_gate(repository):
    assert [
        c.doc_class for c in repository.search_chunks(["eng"], QUERY_VECTOR, 20, section="Body")
    ] == [
        "public",
        "internal",
    ]
    assert repository.search_chunks(["eng"], QUERY_VECTOR, 20, section="Impact") == []
    assert repository.search_chunks(["nobody"], QUERY_VECTOR, 20, section="Body") == []


def test_list_users_and_get_chunk_through_the_gate(repository):
    assert repository.list_users() == []
    repository.upsert_user(User(id="u_x", name="X", persona="engineer", groups=["eng"]))
    assert [u.id for u in repository.list_users()] == ["u_x"]
    found = repository.get_chunk(["eng"], "internal:body")
    assert found is not None
    document, chunk = found
    assert document.doc_id == "internal" and chunk.text == "internal evidence"
    assert repository.get_chunk(["exec"], "internal:body") is None  # not authorized
    assert repository.get_chunk(["eng"], "nope:body") is None  # unknown


def test_hybrid_search_fuses_keyword_rank_with_vector_rank(repository):
    # Vector order for eng is [public, internal]; the keyword "internal" matches only the
    # internal chunk, so fusion lifts it to the top. Authorization is unchanged.
    hybrid = repository.search_chunks(["eng"], QUERY_VECTOR, 20, query_text="internal evidence")
    assert [c.doc_class for c in hybrid] == ["internal", "public"]
    exec_view = repository.search_chunks(["exec"], QUERY_VECTOR, 20, query_text="internal")
    assert sorted(c.doc_class for c in exec_view) == ["finance", "public"]
    assert repository.search_chunks(["nobody"], QUERY_VECTOR, 20, query_text="internal") == []


def test_document_filters_apply_inside_the_gate(repository):
    from datetime import date

    assert repository.search_chunks(["eng"], QUERY_VECTOR, 20, date_from=date(2026, 12, 1)) == []
    assert len(repository.search_chunks(["eng"], QUERY_VECTOR, 20, date_to=date(2026, 11, 1))) == 2
    assert repository.search_chunks(["eng"], QUERY_VECTOR, 20, severity="SEV1") == []
    assert repository.search_chunks(["eng"], QUERY_VECTOR, 20, team="payments") == []
