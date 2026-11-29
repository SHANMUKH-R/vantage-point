"""ASGI entry point and application lifecycle."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI

from vantage_point.appconfig import AppConfig
from vantage_point.core.llm import GroqProvider
from vantage_point.db.pool import create_pool
from vantage_point.dependency_injectors import initialize_app_config
from vantage_point.routes.ask import router as ask_router
from vantage_point.routes.ingest import router as ingest_router
from vantage_point.routes.test_app import router as test_app_router


def create_app(config: AppConfig | None = None, *, env_file: str | Path = ".env") -> FastAPI:
    """Build an app, deferring environment loading until startup."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        settings = initialize_app_config(app, config, env_file=env_file)
        try:
            with (
                create_pool(settings) as pool,
                httpx.Client(timeout=settings.groq_timeout) as client,
            ):
                app.state.db_pool = pool
                app.state.llm_provider = GroqProvider(settings, client)
                try:
                    yield
                finally:
                    del app.state.llm_provider
                    del app.state.db_pool
        finally:
            del app.state.app_config

    application = FastAPI(title="Vantage Point", version="0.1.0", lifespan=lifespan)
    application.include_router(test_app_router)
    application.include_router(ingest_router)
    application.include_router(ask_router)
    return application


app = create_app()
