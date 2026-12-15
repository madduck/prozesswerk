"""ASGI application factory and deployment settings."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI
from pydantic_settings import BaseSettings, SettingsConfigDict

from ..auth.provider import Federation
from ..config.auth import AuthConfig
from ..config.cleanup import CleanupConfig
from ..config.session import SessionConfig
from ..db.engine import database_engine
from . import create_app


class ServerSettings(BaseSettings):
    """Validate environment settings before serving any requests."""

    model_config = SettingsConfigDict(
        env_prefix="PROZESSWERK_", env_nested_delimiter="__", hide_input_in_errors=True
    )
    auth: AuthConfig = AuthConfig()
    federation: Federation | None = None
    session: SessionConfig
    cleanup: CleanupConfig | None = None


def create_server() -> FastAPI:
    """Build the application for an ASGI server in factory mode."""
    settings = ServerSettings()
    engine = database_engine()
    app = create_app(
        engine,
        settings.auth,
        settings.session,
        clock=lambda: datetime.now(UTC),
        cleanup=settings.cleanup,
        federation=settings.federation,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            engine.dispose()

    app.router.lifespan_context = lifespan
    return app
