"""Integration tests use the real migration chain."""

from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine
from sqlmodel import Session


@pytest.fixture
def session(connection: Connection) -> Iterator[Session]:
    """Give each test a migrated database within its rollback boundary."""
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "head")
    with Session(connection, join_transaction_mode="create_savepoint") as session:
        yield session


@pytest.fixture
def app_database(postgres: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    """Use separate logins in a fresh database for tests that commit."""
    with postgres.connect().execution_options(isolation_level="AUTOCOMMIT") as admin:
        name = f"{postgres.url.database}_app"
        # A crashed test can leave this behind. It must not block the next one.
        admin.exec_driver_sql(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        admin.exec_driver_sql(f"CREATE DATABASE {name} OWNER prozesswerk_owner")
        url = postgres.url.set(database=name)
        engine = create_engine(url.set(username="runtime"), hide_parameters=True)
        try:
            monkeypatch.setenv(
                "PROZESSWERK_DATABASE_URL",
                url.set(username="migrator").render_as_string(hide_password=False),
            )
            command.upgrade(Config("alembic.ini"), "head")
            monkeypatch.setenv(
                "PROZESSWERK_DATABASE_URL",
                engine.url.render_as_string(hide_password=False),
            )
            yield engine
        finally:
            engine.dispose()
            admin.exec_driver_sql(f"DROP DATABASE {name} WITH (FORCE)")
