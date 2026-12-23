"""Shared PostgreSQL fixtures and story checks."""

import os
import re
from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pytest
from docker.errors import DockerException
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy

from scripts.check_stories import ROOT, story_errors

# The container engine runs the container, so the socket directory must be bind-mounted
# into this sandbox at the same path. Each run gets its own directory inside it.
SOCKET_DIR = Path(os.environ["XDG_RUNTIME_DIR"]) / "pwk"
# Read here: the autouse fixture below removes PROZESSWERK_* variables per test.
EXTERNAL_DATABASE_URL = os.environ.get("PROZESSWERK_TEST_DATABASE_URL")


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


@pytest.fixture(autouse=True)
def isolate_prozesswerk_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start each test without PROZESSWERK_ settings from the developer's shell."""
    for name in [name for name in os.environ if name.startswith("PROZESSWERK_")]:
        monkeypatch.delenv(name)


@pytest.fixture(scope="session")
def postgres() -> Iterator[Engine]:
    """Use the server named by PROZESSWERK_TEST_DATABASE_URL, else a container."""
    if EXTERNAL_DATABASE_URL is None:
        yield from _container_database()
    else:
        yield from _external_database(EXTERNAL_DATABASE_URL)


def _external_database(url_text: str) -> Iterator[Engine]:
    """Create a throwaway database on an existing server and drop it afterwards.

    The URL names a superuser. The runtime, migrator and reader roles must exist
    and share its password. The first connection stays open and carries the
    database name, so a later run can tell a live run from a crashed one.
    """
    try:
        server = make_url(url_text)
    except ArgumentError:
        # The raw parser error echoes the URL, which holds a password.
        pytest.fail("PROZESSWERK_TEST_DATABASE_URL is not a valid URL", pytrace=False)
    name = f"prozesswerk_test_{uuid4().hex}"
    admin = create_engine(
        server,
        isolation_level="AUTOCOMMIT",
        connect_args={"application_name": name},
        hide_parameters=True,
    )
    engine = create_engine(server.set(database=name), hide_parameters=True)
    with admin.connect() as conn:
        _drop_abandoned_databases(conn)
        conn.exec_driver_sql(f"CREATE DATABASE {name}")
        try:
            with engine.begin() as setup:
                setup.exec_driver_sql(
                    "GRANT USAGE, CREATE ON SCHEMA public TO prozesswerk_owner"
                )
            yield engine
        finally:
            engine.dispose()
            conn.exec_driver_sql(f"DROP DATABASE {name} WITH (FORCE)")
    admin.dispose()


def _drop_abandoned_databases(conn: Connection) -> None:
    """Remove databases of runs that no longer hold their naming connection."""
    abandoned = conn.exec_driver_sql(
        """
        SELECT datname FROM pg_database
        WHERE datname ~ '^prozesswerk_test_[0-9a-f]{32}(_app)?$'
          AND left(datname, 49) NOT IN (
              SELECT application_name FROM pg_stat_activity
          )
        """
    ).scalars()
    for name in abandoned.all():
        conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


def _container_database() -> Iterator[Engine]:
    """Start a disposable PostgreSQL server that listens on a Unix socket.

    No port is published, so parallel runs cannot collide on a host port.
    """
    with ExitStack() as stack:
        run_dir = Path(
            stack.enter_context(
                TemporaryDirectory(dir=SOCKET_DIR, ignore_cleanup_errors=True)
            )
        )
        # The container's postgres user writes the socket. "U" hands ownership over.
        run_dir.chmod(0o777)
        try:
            server = (
                DockerContainer("docker.io/library/postgres:17")
                .with_env("POSTGRES_USER", "test")
                .with_env("POSTGRES_PASSWORD", "test")
                .with_env("POSTGRES_DB", "test")
                .with_volume_mapping(str(run_dir), "/sock", mode="rw,U")
                # Keep the default socket directory: the image's init step uses it.
                .with_command(
                    [
                        "postgres",
                        "-c",
                        "listen_addresses=",
                        "-c",
                        "unix_socket_directories=/var/run/postgresql,/sock",
                    ]
                )
                # The init server also logs "ready", but only the final server runs as PID 1.
                .waiting_for(
                    LogMessageWaitStrategy(
                        re.compile(r"\[1\] LOG: +database system is ready")
                    )
                )
            )
            stack.enter_context(server)
        except DockerException as exc:
            pytest.fail(
                f"Cannot start PostgreSQL. Check the container socket and DOCKER_HOST: "
                f"{exc}",
                pytrace=False,
            )
        engine = create_engine(
            URL.create(
                "postgresql+psycopg",
                username="test",
                password="test",
                database="test",
                query={"host": str(run_dir)},
            )
        )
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
