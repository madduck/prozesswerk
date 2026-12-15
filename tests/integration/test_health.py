"""Load balancers need separate process and migration probes."""

import asyncio

import httpx2
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, Engine, create_engine

from prozesswerk.db.engine import SCHEMA_HEAD

from .test_api import _transport


def test_server_revision_matches_alembic() -> None:
    assert (
        ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
        == SCHEMA_HEAD
    )


def _check(engine: Engine, expected: int) -> None:
    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=_transport(engine), base_url="https://example.org"
        ) as client:
            alive = await client.get("/healthz")
            assert alive.status_code == 200
            assert not alive.content
            ready = await client.get("/readyz")
            assert ready.status_code == expected
            assert not ready.content
            assert ready.headers["cache-control"] == "no-store"

    asyncio.run(exercise())


def test_runtime_readiness_tracks_migration_head(app_database: Engine) -> None:
    _check(app_database, 200)
    migrator = create_engine(app_database.url.set(username="migrator"))
    try:
        with migrator.begin() as conn:
            conn.exec_driver_sql("SET LOCAL ROLE prozesswerk_owner")
            conn.exec_driver_sql("UPDATE alembic_version SET version_num='previous'")
        _check(app_database, 503)
        with migrator.begin() as conn:
            conn.exec_driver_sql("SET LOCAL ROLE prozesswerk_owner")
            conn.exec_driver_sql("DELETE FROM alembic_version")
        _check(app_database, 503)
    finally:
        migrator.dispose()


def test_unmigrated_database_is_alive_but_unready(postgres: Engine) -> None:
    _check(postgres, 503)


def test_readiness_grant(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0010")
    statement = (
        "SELECT has_table_privilege('prozesswerk_app','alembic_version','SELECT')"
    )
    assert connection.exec_driver_sql(statement).scalar_one() is False
    command.upgrade(config, "0011")
    assert connection.exec_driver_sql(statement).scalar_one() is True
    command.downgrade(config, "0010")
    assert connection.exec_driver_sql(statement).scalar_one() is False
