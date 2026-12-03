"""Edge protections: headers, body cap, rate limits, CORS, docs switch, ingest token."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from vantage_point.appconfig import AppConfig
from vantage_point.dependency_injectors import get_db_pool, get_llm_provider
from vantage_point.main import create_app
from vantage_point.middleware import MAX_BODY_BYTES, RateLimiter


def make_client(**values):
    config = AppConfig(_env_file=None, database_url="postgresql://vp:vp@localhost/vp", **values)
    app = create_app(config)
    app.dependency_overrides[get_db_pool] = lambda: MagicMock()
    app.dependency_overrides[get_llm_provider] = lambda: MagicMock()
    return TestClient(app)


def test_security_headers_on_every_response():
    with make_client() as client:
        headers = client.get("/health").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "no-referrer"


def test_oversized_body_is_refused_before_parsing():
    with make_client() as client:
        big = "x" * (MAX_BODY_BYTES + 1)
        response = client.post("/ask", content=big, headers={"content-type": "application/json"})
    assert response.status_code == 413


def test_rate_limiter_counts_per_minute_per_day_and_globally():
    now = [1_000_000.0]
    limiter = RateLimiter(
        requests_per_minute=2,
        daily_requests_per_visitor=3,
        daily_request_cap=4,
        clock=lambda: now[0],
    )
    assert limiter.check("a") is None and limiter.check("a") is None
    assert "minute" in limiter.check("a")
    now[0] += 61
    assert limiter.check("a") is None
    assert "daily limit for this visitor" in limiter.check("a")
    assert limiter.check("b") is None
    assert "daily budget" in limiter.check("c")
    now[0] += 86_400
    assert limiter.check("c") is None


def test_ask_is_rate_limited_but_health_is_not(monkeypatch):
    from vantage_point.db.repository import Repository

    monkeypatch.setattr(Repository, "get_user", lambda self, user_id: None)
    with make_client(requests_per_minute=1) as client:
        first = client.post("/ask", json={"user_id": "u", "question": "q"})
        second = client.post("/ask", json={"user_id": "u", "question": "q"})
        assert first.status_code != 429 and second.status_code == 429
        assert second.headers["retry-after"] == "60"
        assert client.get("/health").status_code == 200


def test_cors_only_when_configured():
    with make_client() as client:
        assert (
            "access-control-allow-origin"
            not in client.get("/health", headers={"Origin": "https://example.org"}).headers
        )
    with make_client(cors_allowed_origins="https://example.org, https://b.test") as client:
        allowed = client.get("/health", headers={"Origin": "https://example.org"})
        assert allowed.headers["access-control-allow-origin"] == "https://example.org"
        other = client.get("/health", headers={"Origin": "https://evil.test"})
        assert "access-control-allow-origin" not in other.headers


def test_api_docs_can_be_switched_off():
    with make_client(api_docs=True) as client:
        assert client.get("/docs").status_code == 200
    with make_client(api_docs=False) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


@pytest.mark.parametrize(
    "token, header, expected",
    [
        ("", None, "open"),
        ("s3cret-token-value", None, 401),
        ("s3cret-token-value", "Bearer wrong", 401),
        ("s3cret-token-value", "Bearer s3cret-token-value", "open"),
    ],
)
def test_ingest_requires_the_token_when_one_is_set(monkeypatch, token, header, expected):
    import vantage_point.routes.ingest.ingest as ingest_module

    monkeypatch.setattr(
        ingest_module,
        "ingest_corpus",
        lambda data_dir, repository: ingest_module.IngestResult(
            users=0, policies=0, documents=0, chunks=0
        ),
    )
    with make_client(ingest_token=token) as client:
        headers = {"Authorization": header} if header else {}
        response = client.post("/ingest", headers=headers)
    if expected == "open":
        assert response.status_code == 200
    else:
        assert response.status_code == expected
