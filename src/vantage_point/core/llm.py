"""Model providers behind one protocol.

The agent loop speaks the OpenAI chat-completions shape (``messages`` with ``tool_calls`` and
``role: tool`` results; ``tools`` as function schemas; a response with ``choices``). Groq
accepts that shape natively. ``AnthropicProvider`` adapts it both ways to the Messages API so
the loop, its retry wrapper and the route's error mapping stay unchanged. Both providers use a
caller-owned ``httpx.Client`` and raise ``httpx.HTTPStatusError`` on failure.

Every response carries ``usage`` as ``{"prompt_tokens", "completion_tokens"}`` so the loop can
account for tokens regardless of provider.
"""

from __future__ import annotations

import json
from typing import Any, Protocol

import httpx

from vantage_point.appconfig import AppConfig

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


class LLMProvider(Protocol):
    def complete(self, system: str, messages: list[dict], tools: list[dict] | None) -> dict: ...


class GroqProvider:
    """Uses a caller-owned HTTP client, which the application closes on shutdown."""

    name = "groq"

    def __init__(self, config: AppConfig, client: httpx.Client) -> None:
        self.config = config
        self.client = client
        self.model = config.groq_model

    def complete(self, system: str, messages: list[dict], tools: list[dict] | None = None) -> dict:
        key = self.config.groq_api_key.get_secret_value()
        if not key:
            raise ValueError("GROQ_API_KEY must be configured to use Groq")
        payload = {
            "model": self.config.groq_model,
            "temperature": self.config.groq_temperature,
            "messages": [{"role": "system", "content": system}, *messages],
        }
        if tools:
            payload["tools"] = tools
        response = self.client.post(
            GROQ_URL, headers={"Authorization": f"Bearer {key}"}, json=payload
        )
        response.raise_for_status()
        data = response.json()
        usage = data.get("usage") or {}
        data["usage"] = {
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
        }
        return data


# ----------------------------------------------------------- Anthropic adapter


def to_anthropic_tools(tools: list[dict] | None) -> list[dict]:
    """OpenAI function schemas -> Anthropic tool definitions."""
    out = []
    for tool in tools or []:
        fn = tool.get("function", tool)
        out.append(
            {
                "name": fn["name"],
                "description": fn.get("description", ""),
                "input_schema": fn.get("parameters")
                or {"type": "object", "properties": {}, "required": []},
            }
        )
    return out


def to_anthropic_messages(messages: list[dict]) -> list[dict]:
    """OpenAI-shaped history -> Anthropic turns.

    Tool results become ``tool_result`` blocks in a user turn; a user text that follows them
    (the loop's nudge or revision feedback) joins the same turn after the results. Consecutive
    same-role turns are merged, which the Messages API requires."""
    turns: list[dict] = []

    def add(role: str, blocks: list[dict]) -> None:
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"].extend(blocks)
        else:
            turns.append({"role": role, "content": list(blocks)})

    for message in messages:
        role = message.get("role")
        if role == "user":
            add("user", [{"type": "text", "text": message.get("content") or ""}])
        elif role == "assistant":
            blocks: list[dict] = []
            if message.get("content"):
                blocks.append({"type": "text", "text": message["content"]})
            for call in message.get("tool_calls") or []:
                fn = call.get("function", {})
                raw = fn.get("arguments") or "{}"
                try:
                    arguments = json.loads(raw) if isinstance(raw, str) else dict(raw)
                except json.JSONDecodeError:
                    arguments = {"_raw": raw}
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": call.get("id", ""),
                        "name": fn.get("name", ""),
                        "input": arguments if isinstance(arguments, dict) else {},
                    }
                )
            if blocks:
                add("assistant", blocks)
        elif role == "tool":
            content = message.get("content")
            add(
                "user",
                [
                    {
                        "type": "tool_result",
                        "tool_use_id": message.get("tool_call_id", ""),
                        "content": content if isinstance(content, str) else json.dumps(content),
                    }
                ],
            )
    return turns


def from_anthropic_response(data: dict) -> dict:
    """Anthropic response -> the OpenAI-shaped dict the loop reads."""
    text_parts: list[str] = []
    tool_calls: list[dict] = []
    for block in data.get("content") or []:
        if block.get("type") == "text":
            text_parts.append(block.get("text") or "")
        elif block.get("type") == "tool_use":
            tool_calls.append(
                {
                    "id": block.get("id", ""),
                    "type": "function",
                    "function": {
                        "name": block.get("name", ""),
                        "arguments": json.dumps(block.get("input") or {}),
                    },
                }
            )
    message: dict[str, Any] = {"role": "assistant", "content": "".join(text_parts) or None}
    if tool_calls:
        message["tool_calls"] = tool_calls
    usage = data.get("usage") or {}
    return {
        "id": data.get("id"),
        "model": data.get("model"),
        "choices": [{"message": message, "finish_reason": data.get("stop_reason")}],
        "usage": {
            "prompt_tokens": int(usage.get("input_tokens") or 0),
            "completion_tokens": int(usage.get("output_tokens") or 0),
        },
    }


class AnthropicProvider:
    """Claude through the Messages API, over the caller-owned HTTP client."""

    name = "anthropic"

    def __init__(self, config: AppConfig, client: httpx.Client) -> None:
        self.config = config
        self.client = client
        self.model = config.anthropic_model

    def complete(self, system: str, messages: list[dict], tools: list[dict] | None = None) -> dict:
        key = self.config.anthropic_api_key.get_secret_value()
        if not key:
            raise ValueError("ANTHROPIC_API_KEY must be configured to use Anthropic")
        payload: dict[str, Any] = {
            "model": self.config.anthropic_model,
            "max_tokens": self.config.anthropic_max_tokens,
            "output_config": {"effort": self.config.anthropic_effort},
            "system": system,
            "messages": to_anthropic_messages(messages),
        }
        if tools:
            payload["tools"] = to_anthropic_tools(tools)
        response = self.client.post(
            ANTHROPIC_URL,
            headers={
                "x-api-key": key,
                "anthropic-version": ANTHROPIC_VERSION,
                "content-type": "application/json",
            },
            json=payload,
        )
        response.raise_for_status()
        return from_anthropic_response(response.json())


def build_provider(config: AppConfig, client: httpx.Client) -> LLMProvider:
    """The provider named by ``LLM_PROVIDER``."""
    if config.llm_provider == "anthropic":
        return AnthropicProvider(config, client)
    return GroqProvider(config, client)
