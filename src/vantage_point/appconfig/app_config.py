"""Typed settings loaded from the environment and a local .env file."""

from pathlib import Path
from typing import Any, Literal, cast

from fastapi import Request
from pydantic import Field, PostgresDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
        hide_input_in_errors=True,
    )

    app_name: str = Field(default="Vantage Point", min_length=1)
    database_url: PostgresDsn = Field(repr=False)
    guardrails: bool = True
    health_status: str = Field(default="Ok", min_length=1)
    db_pool_max_size: int = Field(default=10, ge=1)
    db_pool_timeout: float = Field(default=10, gt=0)
    data_dir: Path = Path("data")
    groq_api_key: SecretStr = Field(default=SecretStr(""), repr=False)
    groq_model: str = Field(default="llama-3.3-70b-versatile", min_length=1)
    groq_timeout: float = Field(default=30, gt=0)
    groq_temperature: float = Field(default=0.0, ge=0, le=2)
    llm_provider: Literal["anthropic", "groq"] = "anthropic"
    anthropic_api_key: SecretStr = Field(default=SecretStr(""), repr=False)
    anthropic_model: str = Field(default="claude-haiku-5-5", min_length=1)
    anthropic_max_tokens: int = Field(default=4096, ge=256, le=32000)
    anthropic_effort: Literal["low", "medium", "high"] = "low"
    llm_timeout: float = Field(default=60, gt=0)
    agent_max_rounds: int = Field(default=6, ge=1, le=12)
    # Public-deployment guards (see docs/adr/0004-public-deployment.md).
    api_docs: bool = True
    cors_allowed_origins: str = ""
    client_ip_header: str = ""
    requests_per_minute: int = Field(default=30, ge=1)
    daily_requests_per_visitor: int = Field(default=200, ge=1)
    daily_request_cap: int = Field(default=1000, ge=1)
    ingest_token: SecretStr = Field(default=SecretStr(""), repr=False)
    demo_endpoint: bool = True

    def __init__(self, **values: Any) -> None:
        """Allow required fields to come from BaseSettings' environment sources."""
        # An explicit constructor keeps type checkers from requiring env-backed
        # fields as arguments. BaseSettings still validates every field at runtime.
        super().__init__(**values)


def get_app_config(request: Request) -> AppConfig:
    """Return the configuration validated during this app's startup."""
    return cast(AppConfig, request.app.state.app_config)
