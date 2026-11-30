"""Startup initialization and annotated dependencies for routes."""

from pathlib import Path
from typing import Annotated, cast

from fastapi import Depends, FastAPI, Request
from psycopg_pool import ConnectionPool

from vantage_point.appconfig import AppConfig, get_app_config
from vantage_point.core.llm import LLMProvider

AppConfigDep = Annotated[AppConfig, Depends(get_app_config)]


def get_db_pool(request: Request) -> ConnectionPool:
    return cast(ConnectionPool, request.app.state.db_pool)


def get_llm_provider(request: Request) -> LLMProvider:
    return cast(LLMProvider, request.app.state.llm_provider)


DbPoolDep = Annotated[ConnectionPool, Depends(get_db_pool)]
LLMProviderDep = Annotated[LLMProvider, Depends(get_llm_provider)]


def initialize_app_config(
    app: FastAPI, config: AppConfig | None = None, *, env_file: str | Path = ".env"
) -> AppConfig:
    """Validate configuration before serving requests and retain it on app state."""
    app.state.app_config = config if config is not None else AppConfig(_env_file=env_file)
    return cast(AppConfig, app.state.app_config)
