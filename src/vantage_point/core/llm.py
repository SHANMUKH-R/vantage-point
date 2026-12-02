"""Minimal provider interface and Groq's OpenAI-compatible chat implementation."""

from typing import Protocol

import httpx

from vantage_point.appconfig import AppConfig


class LLMProvider(Protocol):
    def complete(self, system: str, messages: list[dict], tools: list[dict] | None) -> dict: ...


class GroqProvider:
    """Uses a caller-owned HTTP client, which the application closes on shutdown."""

    def __init__(self, config: AppConfig, client: httpx.Client) -> None:
        self.config = config
        self.client = client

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
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json=payload,
        )
        response.raise_for_status()
        return response.json()
