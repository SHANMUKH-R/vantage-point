"""Provider requests are tested without real credentials or network calls."""

import json

import httpx
import pytest

from vantage_point.appconfig import AppConfig
from vantage_point.core.llm import GroqProvider


def config(**values):
    return AppConfig(
        _env_file=None,
        database_url="postgresql://vp:vp@localhost/vp",
        groq_api_key="test-key",
        groq_model="test-model",
        **values,
    )


@pytest.mark.parametrize("tools", [None, [{"type": "function", "function": {"name": "search"}}]])
def test_groq_request_and_response(tools):
    messages = [{"role": "user", "content": "Question"}]
    expected = {"choices": [{"message": {"role": "assistant", "content": "Answer"}}]}

    def respond(request):
        assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        assert body["model"] == "test-model"
        assert body["messages"] == [{"role": "system", "content": "Instructions"}, *messages]
        if tools:
            assert body["tools"] == tools
        else:
            assert "tools" not in body
        return httpx.Response(200, json=expected)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert GroqProvider(config(), client).complete("Instructions", messages, tools) == {
            **expected,
            "usage": {"prompt_tokens": 0, "completion_tokens": 0},
        }
    assert messages == [{"role": "user", "content": "Question"}]


def test_groq_http_errors_propagate():
    with (
        httpx.Client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(429, json={"error": "limit"})
            )
        ) as client,
        pytest.raises(httpx.HTTPStatusError),
    ):
        GroqProvider(config(), client).complete("Instructions", [])


def test_api_key_is_hidden_and_required_only_for_completion():
    settings = config()
    assert "test-key" not in repr(settings)
    assert "test-key" not in settings.model_dump_json()
    empty = settings.model_copy(update={"groq_api_key": type(settings.groq_api_key)("")})
    with httpx.Client() as client, pytest.raises(ValueError, match="GROQ_API_KEY"):
        GroqProvider(empty, client).complete("Instructions", [])
