"""ASGI application factory and deployment settings."""

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import partial
from typing import Any

from fastapi import FastAPI
from pydantic import SecretStr
from pydantic_settings import (
    BaseSettings,
    InitSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from ..auth.credentials import CredentialKeys
from ..auth.provider import Federation
from ..config.auth import AuthConfig
from ..config.cleanup import CleanupConfig
from ..config.environment import read_section
from ..config.session import SessionConfig
from ..db.engine import database_engine
from ..notifications.delivery import deliver
from ..notifications.targets import system_resolver
from ..processes.escalation import watch
from ..queue.worker import serve
from . import create_app

logger = logging.getLogger(__name__)


class ServerSettings(BaseSettings):
    """Validate environment settings before serving any requests."""

    model_config = SettingsConfigDict(
        env_prefix="PROZESSWERK_", hide_input_in_errors=True
    )
    data_database_url: SecretStr | None = None
    auth: AuthConfig = AuthConfig()
    federation: Federation | None = None
    secrets: CredentialKeys | None = None
    session: SessionConfig
    cleanup: CleanupConfig | None = None

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Read the environment only, by the names in `config.environment`."""
        # The model names a missing signing key itself.
        values: dict[str, Any] = {"session": read_section("session")}
        for name in ("auth", "federation", "secrets", "cleanup"):
            if section := read_section(name):
                values[name] = section
        if "federation" in values:
            # Any one variable turns OIDC on, so that a missing one is reported.
            values["federation"] = {"provider": {}, "keys": {}} | values["federation"]
        if url := os.environ.get("PROZESSWERK_DATA_DATABASE_URL"):
            values["data_database_url"] = url
        return init_settings, InitSettingsSource(settings_cls, values)


def _clock() -> datetime:
    return datetime.now(UTC)


def create_server() -> FastAPI:
    """Build the application for an ASGI server in factory mode."""
    # Uvicorn configures only its own loggers; the root logger would stay at
    # WARNING and drop the engine's INFO records.
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    settings = ServerSettings()
    if settings.secrets is None:
        logger.warning(
            "Webhooks are off: set PROZESSWERK_WEBHOOKS_ACTIVE_KEY and "
            "PROZESSWERK_WEBHOOKS_KEYS."
        )
    engine = database_engine()
    reader = (
        database_engine(settings.data_database_url)
        if settings.data_database_url
        else None
    )
    app = create_app(
        engine,
        settings.auth,
        settings.session,
        clock=_clock,
        cleanup=settings.cleanup,
        data_engine=reader,
        federation=settings.federation,
        secrets=settings.secrets,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        stop = asyncio.Event()
        watcher = asyncio.create_task(watch(engine, _clock, stop))
        # Deliveries open sealed secrets, so they need the secrets ring.
        consumer = None
        if settings.secrets is not None:
            url = engine.url.set(drivername="postgresql").render_as_string(
                hide_password=False
            )
            deliver_one = partial(
                deliver,
                engine,
                settings.secrets,
                None,
                system_resolver,
                _clock,
            )
            consumer = asyncio.create_task(serve(url, deliver_one, stop))
        try:
            yield
        finally:
            stop.set()
            await watcher
            if consumer is not None:
                await consumer
            engine.dispose()
            if reader is not None:
                reader.dispose()

    app.router.lifespan_context = lifespan
    return app
