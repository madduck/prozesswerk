"""The PostgreSQL fixtures use the named server and survive crashed runs."""

import os
from uuid import uuid4

import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url

from tests.conftest import _drop_abandoned_databases

# Read at import time: the autouse fixture in tests/conftest.py removes the variable.
EXTERNAL_DATABASE_URL = os.environ.get("PROZESSWERK_TEST_DATABASE_URL")


@pytest.mark.skipif(
    EXTERNAL_DATABASE_URL is None, reason="PROZESSWERK_TEST_DATABASE_URL is unset"
)
def test_fixture_connects_to_the_named_server(postgres: Engine) -> None:
    assert EXTERNAL_DATABASE_URL is not None
    expected = make_url(EXTERNAL_DATABASE_URL)
    assert (postgres.url.host, postgres.url.port) == (expected.host, expected.port)


def test_a_run_removes_databases_of_crashed_runs_only(postgres: Engine) -> None:
    """Drop databases without a naming connection, and keep those of a live run."""
    crashed, live = (f"prozesswerk_test_{uuid4().hex}" for _ in range(2))
    names = {crashed, f"{crashed}_app", live, f"{live}_app"}
    holder = create_engine(postgres.url, connect_args={"application_name": live})
    with (
        holder.connect(),
        postgres.connect().execution_options(isolation_level="AUTOCOMMIT") as conn,
    ):
        try:
            for name in names:
                conn.exec_driver_sql(f"CREATE DATABASE {name}")
            _drop_abandoned_databases(conn)
            existing = set(
                conn.exec_driver_sql("SELECT datname FROM pg_database").scalars()
            )
            assert names & existing == {live, f"{live}_app"}
        finally:
            for name in names:
                conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {name}")
    holder.dispose()


def test_a_leftover_application_database_does_not_block_the_next_test(
    postgres: Engine, request: pytest.FixtureRequest
) -> None:
    with postgres.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql(f"CREATE DATABASE {postgres.url.database}_app")
    engine = request.getfixturevalue("app_database")
    with engine.connect() as conn:
        assert conn.exec_driver_sql('SELECT count(*) FROM "user"').scalar() == 0
