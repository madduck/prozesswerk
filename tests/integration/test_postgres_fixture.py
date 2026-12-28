"""The PostgreSQL fixtures and scripts.run_tests share one server safely."""

import os

import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url

from prozesswerk.db.engine import database_ready
from scripts.run_tests import temporary_database

# Read at import time: the autouse fixture in tests/conftest.py removes the variable.
EXTERNAL_DATABASE_URL = os.environ.get("PROZESSWERK_TEST_DATABASE_URL")
needs_server = pytest.mark.skipif(
    EXTERNAL_DATABASE_URL is None, reason="PROZESSWERK_TEST_DATABASE_URL is unset"
)


@needs_server
def test_fixture_connects_to_the_named_server(postgres: Engine) -> None:
    assert EXTERNAL_DATABASE_URL is not None
    expected = make_url(EXTERNAL_DATABASE_URL)
    assert (postgres.url.host, postgres.url.port) == (expected.host, expected.port)


@needs_server
def test_temporary_database_is_migrated_exclusive_and_removed(
    postgres: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It replaces what a killed run left, and is gone even after a failure."""
    assert EXTERNAL_DATABASE_URL is not None
    password = make_url(EXTERNAL_DATABASE_URL).password
    assert password is not None
    monkeypatch.setenv("PROZESSWERK_DATABASE_URL", EXTERNAL_DATABASE_URL)
    monkeypatch.setenv("PROZESSWERK_DB_ADMIN_PASSWORD", password)
    monkeypatch.setenv("PROZESSWERK_DB_MIGRATOR_PASSWORD", password)
    name = "prozesswerk_test_probe"
    with postgres.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        for leftover in (name, f"{name}_blank", f"{name}_blank_app"):
            conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {leftover}")
            conn.exec_driver_sql(f"CREATE DATABASE {leftover}")
        with pytest.raises(ZeroDivisionError), temporary_database(name) as url:
            engine = create_engine(url)
            assert database_ready(engine)
            engine.dispose()
            with (
                pytest.raises(SystemExit, match="Another test run"),
                temporary_database(name),
            ):
                pass
            raise ZeroDivisionError
        remaining = conn.exec_driver_sql(
            "SELECT datname FROM pg_database WHERE starts_with(datname, %s)", (name,)
        )
        assert remaining.scalars().all() == []


def test_a_leftover_application_database_does_not_block_the_next_test(
    postgres: Engine, request: pytest.FixtureRequest
) -> None:
    with postgres.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql(f"CREATE DATABASE {postgres.url.database}_app")
    engine = request.getfixturevalue("app_database")
    with engine.connect() as conn:
        assert conn.exec_driver_sql('SELECT count(*) FROM "user"').scalar() == 0
