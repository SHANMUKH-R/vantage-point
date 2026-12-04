"""The Anthropic adapter: OpenAI-shaped loop traffic in, Messages API out, and back."""

import json

import httpx
import pytest

from vantage_point.appconfig import AppConfig
from vantage_point.core.llm import (
    ANTHROPIC_URL,
    AnthropicProvider,
    GroqProvider,
    build_provider,
    from_anthropic_response,
    to_anthropic_messages,
    to_anthropic_tools,
)


def config(**values):
    return AppConfig(
        _env_file=None,
        database_url="postgresql://vp:vp@localhost/vp",
        anthropic_api_key="anthropic-test-key",
        anthropic_model="claude-test",
        **values,
    )


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "retrieve_evidence",
            "description": "Search.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    }
]


def test_tools_become_input_schema():
    assert to_anthropic_tools(TOOLS) == [
        {
            "name": "retrieve_evidence",
            "description": "Search.",
            "input_schema": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        }
    ]


def test_tool_results_and_following_nudge_fold_into_one_user_turn():
    history = [
        {"role": "user", "content": "Why?"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "retrieve_evidence", "arguments": '{"query": "q"}'},
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "name": "retrieve_evidence",
            "content": '{"a":1}',
        },
        {"role": "user", "content": "Finish by calling submit_answer."},
    ]
    turns = to_anthropic_messages(history)
    assert [t["role"] for t in turns] == ["user", "assistant", "user"]
    assert turns[1]["content"] == [
        {"type": "tool_use", "id": "call_1", "name": "retrieve_evidence", "input": {"query": "q"}}
    ]
    assert turns[2]["content"] == [
        {"type": "tool_result", "tool_use_id": "call_1", "content": '{"a":1}'},
        {"type": "text", "text": "Finish by calling submit_answer."},
    ]


def test_response_tool_use_becomes_tool_calls_and_usage_is_normalized():
    data = {
        "id": "msg_1",
        "model": "claude-test",
        "stop_reason": "tool_use",
        "content": [
            {"type": "text", "text": "Looking."},
            {"type": "tool_use", "id": "toolu_1", "name": "submit_answer", "input": {"text": "x"}},
        ],
        "usage": {"input_tokens": 12, "output_tokens": 5},
    }
    out = from_anthropic_response(data)
    message = out["choices"][0]["message"]
    assert message["content"] == "Looking."
    assert message["tool_calls"] == [
        {
            "id": "toolu_1",
            "type": "function",
            "function": {"name": "submit_answer", "arguments": json.dumps({"text": "x"})},
        }
    ]
    assert out["usage"] == {"prompt_tokens": 12, "completion_tokens": 5}
    plain = from_anthropic_response({"content": [{"type": "text", "text": "hi"}]})
    assert plain["choices"][0]["message"] == {"role": "assistant", "content": "hi"}


def test_anthropic_request_shape_and_headers():
    seen = {}

    def respond(request):
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "ok"}],
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        out = AnthropicProvider(config(), client).complete(
            "Rules", [{"role": "user", "content": "Q"}], TOOLS
        )
    assert seen["url"] == ANTHROPIC_URL
    assert seen["headers"]["x-api-key"] == "anthropic-test-key"
    assert seen["headers"]["anthropic-version"]
    body = seen["body"]
    assert body["model"] == "claude-test" and body["system"] == "Rules"
    assert body["max_tokens"] == 4096 and "temperature" not in body
    assert body["output_config"] == {"effort": "low"}
    assert body["messages"] == [{"role": "user", "content": [{"type": "text", "text": "Q"}]}]
    assert body["tools"][0]["name"] == "retrieve_evidence"
    assert out["choices"][0]["message"]["content"] == "ok"


def test_anthropic_errors_propagate_as_httpx_errors_and_key_is_required():
    with (
        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(529))) as client,
        pytest.raises(httpx.HTTPStatusError),
    ):
        AnthropicProvider(config(), client).complete("s", [{"role": "user", "content": "q"}])
    empty = config().model_copy(update={"anthropic_api_key": type(config().anthropic_api_key)("")})
    with httpx.Client() as client, pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        AnthropicProvider(empty, client).complete("s", [])
    assert "anthropic-test-key" not in repr(config())


def test_build_provider_follows_llm_provider_setting():
    with httpx.Client() as client:
        assert isinstance(build_provider(config(), client), AnthropicProvider)
        assert isinstance(build_provider(config(llm_provider="groq"), client), GroqProvider)
