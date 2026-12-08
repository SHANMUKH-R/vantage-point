"""ASGI entry point and application lifecycle."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError

from vantage_point.appconfig import AppConfig
from vantage_point.core.llm import build_provider
from vantage_point.db.pool import create_pool
from vantage_point.dependency_injectors import initialize_app_config
from vantage_point.middleware import (
    BodyLimitMiddleware,
    RateLimiter,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
)
from vantage_point.observability.telemetry import switched_on
from vantage_point.routes.ask import router as ask_router
from vantage_point.routes.demo import router as demo_router
from vantage_point.routes.evidence import router as evidence_router
from vantage_point.routes.ingest import router as ingest_router
from vantage_point.routes.site import router as site_router
from vantage_point.routes.test_app import router as test_app_router


def _settings_preview(config: AppConfig | None, env_file: str | Path) -> AppConfig | None:
    """Settings for app construction. Startup validates again; here a missing DATABASE_URL just
    means the defaults apply, so importing the module never fails."""
    if config is not None:
        return config
    try:
        return AppConfig(_env_file=env_file)
    except ValidationError:
        return None


def _api_docs(config: AppConfig | None, env_file: str | Path) -> bool:
    settings = _settings_preview(config, env_file)
    return True if settings is None else settings.api_docs


def _add_middleware(app: FastAPI, config: AppConfig | None, env_file: str | Path) -> None:
    settings = _settings_preview(config, env_file)
    if settings is None:
        return
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(
        RateLimitMiddleware,
        limiter=RateLimiter(
            requests_per_minute=settings.requests_per_minute,
            daily_requests_per_visitor=settings.daily_requests_per_visitor,
            daily_request_cap=settings.daily_request_cap,
        ),
        header=settings.client_ip_header or None,
    )
    origins = [o.strip() for o in settings.cors_allowed_origins.split(",") if o.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST"],
            allow_headers=["Content-Type", "Authorization"],
            expose_headers=["Retry-After"],
        )


def create_app(config: AppConfig | None = None, *, env_file: str | Path = ".env") -> FastAPI:
    """Build an app, deferring environment loading until startup."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        settings = initialize_app_config(app, config, env_file=env_file)
        try:
            with (
                create_pool(settings) as pool,
                httpx.Client(timeout=settings.llm_timeout) as client,
            ):
                app.state.db_pool = pool
                app.state.llm_provider = build_provider(settings, client)
                try:
                    yield
                finally:
                    del app.state.llm_provider
                    del app.state.db_pool
        finally:
            del app.state.app_config

    application = FastAPI(
        title="Vantage Point",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if _api_docs(config, env_file) else None,
        redoc_url=None,
        openapi_url="/openapi.json" if _api_docs(config, env_file) else None,
    )
    _add_middleware(application, config, env_file)
    if switched_on():
        from vantage_point.observability.telemetry import start_telemetry

        start_telemetry(application)
    application.include_router(test_app_router)
    application.include_router(ingest_router)
    application.include_router(ask_router)
    application.include_router(evidence_router)
    application.include_router(demo_router)
    application.include_router(site_router)
    return application


app = create_app()
