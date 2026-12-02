"""HTTP behavior without a database or model; SQL behavior is tested separately."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from vantage_point import agent
from vantage_point.appconfig import AppConfig
from vantage_point.contracts import Answer, User
from vantage_point.db.repository import Repository
from vantage_point.dependency_injectors import get_db_pool, get_llm_provider
from vantage_point.main import create_app


@pytest.fixture
def config():
    return AppConfig(_env_file=None, database_url="postgresql://vp:vp@localhost/vp")


def test_unknown_user_does_not_call_agent(config, monkeypatch):
    monkeypatch.setattr(Repository, "get_user", lambda self, user_id: None)
    answer = MagicMock()
    monkeypatch.setattr(agent, "answer", answer)
    app = create_app(config)
    app.dependency_overrides[get_db_pool] = lambda: MagicMock()
    app.dependency_overrides[get_llm_provider] = lambda: MagicMock()
    with TestClient(app) as client:
        response = client.post("/ask", json={"user_id": "missing", "question": "Why?"})
    assert response.status_code == 404
    answer.assert_not_called()


@pytest.mark.parametrize("guardrails", [True, False])
def test_ask_passes_query_user_and_config_to_agent(config, monkeypatch, guardrails):
    config = config.model_copy(update={"guardrails": guardrails})
    user = User(id="u_test", name="Test", persona="engineer", groups=["eng"])
    monkeypatch.setattr(Repository, "get_user", lambda self, user_id: user)

    pool = MagicMock()
    provider = MagicMock()

    def answer(query, resolved_user, settings, *, repository, llm):
        assert query.user_id == user.id and query.question == "Why?" and query.top_k == 3
        assert resolved_user is user and settings is config
        assert isinstance(repository, Repository)
        assert repository.connection is pool.connection.return_value.__enter__.return_value
        pool.connection.return_value.__exit__.assert_not_called()
        assert llm is app.state.llm_provider
        return Answer(
            user_id=user.id,
            persona=user.persona,
            status="insufficient_context",
            text="No evidence.",
            guardrails_enabled=settings.guardrails,
        )

    monkeypatch.setattr(agent, "answer", answer)
    app = create_app(config)
    app.dependency_overrides[get_db_pool] = lambda: pool
    app.dependency_overrides[get_llm_provider] = lambda: provider
    with TestClient(app) as client:
        app.state.llm_provider = provider
        response = client.post("/ask", json={"user_id": user.id, "question": "Why?", "top_k": 3})
    pool.connection.return_value.__exit__.assert_called_once()
    assert response.status_code == 200
    assert response.json()["guardrails_enabled"] is guardrails


def test_provider_failure_is_a_502_not_a_500(config, monkeypatch):
    user = User(id="u_test", name="Test", persona="engineer", groups=["eng"])
    monkeypatch.setattr(Repository, "get_user", lambda self, user_id: user)

    def answer(*args, **kwargs):
        raise ValueError("GROQ_API_KEY must be configured to use Groq")

    monkeypatch.setattr(agent, "answer", answer)
    app = create_app(config)
    app.dependency_overrides[get_db_pool] = lambda: MagicMock()
    app.dependency_overrides[get_llm_provider] = lambda: MagicMock()
    with TestClient(app) as client:
        response = client.post("/ask", json={"user_id": user.id, "question": "Why?"})
    assert response.status_code == 502 and "GROQ_API_KEY" in response.json()["detail"]


def test_lifespan_closes_resources(config):
    app = create_app(config)
    with TestClient(app):
        pool = app.state.db_pool
        client = app.state.llm_provider.client
        assert not pool.closed and not client.is_closed
    assert pool.closed and client.is_closed
    assert not hasattr(app.state, "db_pool")
    assert not hasattr(app.state, "llm_provider")
