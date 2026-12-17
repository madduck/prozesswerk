"""Shared PostgreSQL fixtures and story checks."""

from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path

import pytest
from docker.errors import DockerException
from sqlalchemy import Connection, Engine, create_engine
from testcontainers.community.postgres import PostgresContainer

from scripts.check_stories import ROOT, story_errors


def pytest_addoption(parser: pytest.Parser) -> None:
    """Require every active story for release verification."""
    parser.addoption("--release-stories", action="store_true")


def pytest_sessionfinish(session: pytest.Session) -> None:
    """Check traceability when pytest collects the whole suite."""
    if {Path(arg).resolve() for arg in session.config.args} not in (
        {ROOT / "tests"},
        {ROOT},
    ):
        return
    marked = [
        mark.args[0] for item in session.items for mark in item.iter_markers("story")
    ]
    pending = (ROOT / "tests/pending-stories.txt").read_text(encoding="utf-8").split()
    release = session.config.getoption("--release-stories")
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if pending and not release:
        reporter.write_line(
            f"{len(pending)} stories pending: tests/pending-stories.txt"
        )
    errors = story_errors(
        (ROOT / "docs/user-stories.md").read_text(encoding="utf-8"),
        marked,
        pending,
        release=release,
    )
    if release:
        errors.extend(
            f"Skipped story test: {item.nodeid}"
            for item in session.items
            if item.get_closest_marker("story") and item.get_closest_marker("skip")
        )
    if errors:
        if session.exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
        reporter.write_sep("=", f"Story traceability: {len(errors)} errors")
        for error in errors:
            reporter.write_line(error)


@pytest.fixture(scope="session")
def postgres() -> Iterator[Engine]:
    """Start a disposable PostgreSQL server for database tests."""
    with ExitStack() as stack:
        try:
            server = PostgresContainer(
                "docker.io/library/postgres:17", driver="psycopg"
            )
            # Use the Docker SDK binding because with_bind_ports accepts only a port.
            server.ports["5432"] = ("127.0.0.1", 15432)
            stack.enter_context(server)
        except DockerException as exc:
            pytest.fail(
                f"Cannot start PostgreSQL. Check the container socket, DOCKER_HOST "
                f"and whether 127.0.0.1:15432 is free: {exc}",
                pytrace=False,
            )
        engine = create_engine(server.get_connection_url())
        stack.callback(engine.dispose)
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE ROLE prozesswerk_owner NOLOGIN")
            conn.exec_driver_sql("CREATE ROLE prozesswerk_app NOLOGIN")
            conn.exec_driver_sql("CREATE ROLE prozesswerk_data NOLOGIN")
            conn.exec_driver_sql(
                "CREATE ROLE reader LOGIN PASSWORD 'test' IN ROLE prozesswerk_data"
            )
            conn.exec_driver_sql(
                "GRANT USAGE, CREATE ON SCHEMA public TO prozesswerk_owner"
            )
            conn.exec_driver_sql(
                "CREATE ROLE migrator LOGIN PASSWORD 'test' NOINHERIT IN ROLE prozesswerk_owner"
            )
            conn.exec_driver_sql(
                "CREATE ROLE runtime LOGIN PASSWORD 'test' IN ROLE prozesswerk_app"
            )
        yield engine


@pytest.fixture
def connection(postgres: Engine) -> Iterator[Connection]:
    """Roll back all changes when the test ends."""
    with postgres.connect() as conn, conn.begin() as transaction:
        yield conn
        transaction.rollback()
