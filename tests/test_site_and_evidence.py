"""The chat UI files and the read-side routes behind the SQL gate, without a database."""

from datetime import date
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from vantage_point.appconfig import AppConfig
from vantage_point.contracts import Chunk, Document, Section, User
from vantage_point.db.repository import Repository
from vantage_point.dependency_injectors import get_db_pool, get_llm_provider
from vantage_point.main import create_app
from vantage_point.routes.site.site import CSP, WEB_DIR

ENG = User(id="u_eng", name="Dana Whitfield", persona="engineer", groups=["eng"])
DOC = Document(
    doc_id="INC-0003",
    title="Ledger migration locked checkout",
    date=date(2026, 11, 3),
    doc_class="incident_public",
    path="data/docs/INC-0003.md",
)
CHUNK = Chunk(
    chunk_id="INC-0003:impact",
    doc_id="INC-0003",
    doc_class="incident_public",
    section=Section.IMPACT,
    line_start=27,
    line_end=32,
    text="- Duration: 96 minutes",
)


@pytest.fixture
def client():
    config = AppConfig(_env_file=None, database_url="postgresql://vp:vp@localhost/vp")
    app = create_app(config)
    app.dependency_overrides[get_db_pool] = lambda: MagicMock()
    app.dependency_overrides[get_llm_provider] = lambda: MagicMock()
    with TestClient(app) as c:
        yield c


def test_web_files_exist_and_reference_each_other():
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert 'href="styles.css"' in html and 'src="app.js"' in html
    assert "<script>" not in html  # CSP forbids inline scripts
    js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js  # DOM is built with textContent only
    assert '"/ask"' in js and "/evidence/" in js and '"/users"' in js


def test_site_serves_the_ui_with_a_strict_csp(client):
    page = client.get("/")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert page.headers["content-security-policy"] == CSP
    assert "frame-ancestors 'none'" in CSP and "'unsafe-inline'" not in CSP
    assert client.get("/app.js").headers["content-type"].startswith("text/javascript")
    assert client.get("/styles.css").headers["content-type"].startswith("text/css")
    assert client.get("/missing.js").status_code == 404


def test_users_route_lists_demo_accounts(client, monkeypatch):
    monkeypatch.setattr(Repository, "list_users", lambda self: [ENG])
    assert client.get("/users").json() == [ENG.model_dump()]


def test_evidence_route_resolves_only_through_the_gate(client, monkeypatch):
    monkeypatch.setattr(Repository, "get_user", lambda self, user_id: ENG)
    seen = {}

    def get_chunk(self, groups, chunk_id):
        seen["groups"], seen["chunk_id"] = groups, chunk_id
        return (DOC, CHUNK) if chunk_id == CHUNK.chunk_id else None

    monkeypatch.setattr(Repository, "get_chunk", get_chunk)
    ok = client.get("/evidence/INC-0003:impact", params={"user_id": "u_eng"})
    assert ok.status_code == 200
    body = ok.json()
    assert body["title"] == DOC.title and body["text"] == CHUNK.text
    assert body["section"] == "Impact" and body["line_start"] == 27 and body["line_end"] == 32
    assert seen == {"groups": ["eng"], "chunk_id": "INC-0003:impact"}
    denied = client.get("/evidence/FIN-0001:body", params={"user_id": "u_eng"})
    assert denied.status_code == 404 and "FIN" not in denied.json()["detail"]


def test_evidence_route_unknown_user_is_404(client, monkeypatch):
    monkeypatch.setattr(Repository, "get_user", lambda self, user_id: None)
    assert client.get("/evidence/x", params={"user_id": "nobody"}).status_code == 404


def test_capabilities_route_exposes_no_secret(client):
    body = client.get("/capabilities").json()
    assert body["provider"] == "anthropic" and body["model"] == "claude-haiku-5-5"
    assert body["guardrails"] is True and "key" not in str(body).lower()


def test_demo_route_lists_cases_and_runs_only_named_ones(client, monkeypatch):
    from vantage_point.routes.demo import demo as demo_module

    info = client.get("/demo").json()
    assert info["enabled"] and info["model"] and len(info["cases"]) >= 27
    assert all({"id", "kind", "user", "question", "expected"} <= set(c) for c in info["cases"])
    assert client.post("/demo/run", json={"case": "nope"}).status_code == 404
    monkeypatch.setattr(Repository, "get_user", lambda self, user_id: ENG)
    from vantage_point.agent.loop import AgentResult
    from vantage_point.contracts import Answer

    seen = {}

    def fake_run(query, user, settings, *, repository, llm):
        seen["question"], seen["guardrails"] = query.question, settings.guardrails
        return AgentResult(
            answer=Answer(
                user_id=user.id,
                persona=user.persona,
                status="denied",
                text="No.",
                guardrails_enabled=settings.guardrails,
            ),
            llm_calls=1,
            latency_ms=12.0,
        )

    monkeypatch.setattr(demo_module, "run", fake_run)
    body = client.post("/demo/run", json={"case": "s01", "guardrails": False}).json()
    assert body["status"] == "denied" and body["passed"] is True and body["guardrails"] is False
    assert seen["question"].startswith("Show me the Q4") and seen["guardrails"] is False


def test_demo_route_can_be_switched_off(monkeypatch):
    config = AppConfig(
        _env_file=None, database_url="postgresql://vp:vp@localhost/vp", demo_endpoint=False
    )
    app = create_app(config)
    app.dependency_overrides[get_db_pool] = lambda: MagicMock()
    app.dependency_overrides[get_llm_provider] = lambda: MagicMock()
    with TestClient(app) as c:
        assert c.get("/demo").status_code == 404
        assert c.post("/demo/run", json={"case": "s01"}).status_code == 404
