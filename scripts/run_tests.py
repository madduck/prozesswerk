"""Run the tests on a temporary database that belongs to the current branch.

Load the settings of the development server, then run from the repository root:

    set -a; . ./env.example; set +a
    uv run --locked pwk_run_tests [PYTEST ARGUMENTS]

The script creates a database, runs all migrations, runs pytest and drops the
database, also when a test fails. The name comes from the project and the branch,
so branches can run at the same time. A second run of the same branch refuses to
start. If a run is killed, the next one of that branch removes its databases.
"""

import os
import re
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256

from sqlalchemy import Connection, create_engine
from sqlalchemy.engine import URL

from scripts.migrate import ROOT, login_url, migrate


def current_branch() -> str:
    """Return the branch, or the commit when no branch is checked out."""

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, check=True, text=True
        ).stdout.strip()

    return git("branch", "--show-current") or git("rev-parse", "--short", "HEAD")


def database_name(branch: str) -> str:
    """Name the database of a branch.

    The hash keeps branches apart that read the same after the replacement or the
    cut. PostgreSQL allows 63 bytes, and the fixtures append up to 10.
    """
    slug = re.sub(r"[^a-z0-9]+", "_", branch.lower()).strip("_")[:24]
    return f"prozesswerk_test_{slug}_{sha256(branch.encode()).hexdigest()[:8]}"


def _drop(conn: Connection, name: str) -> None:
    # The fixtures in tests/ add these suffixes.
    for suffix in ("_blank_app", "_blank", ""):
        conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {name}{suffix} WITH (FORCE)")


@contextmanager
def temporary_database(name: str) -> Iterator[URL]:
    """Create and migrate a database, and drop it at the end.

    Raises:
        SystemExit: A setting is missing, or another run uses this name.
    """
    server = login_url("postgres", "PROZESSWERK_DB_ADMIN_PASSWORD").set(
        database="postgres"
    )
    migrator = login_url("migrator", "PROZESSWERK_DB_MIGRATOR_PASSWORD")
    admin = create_engine(server, isolation_level="AUTOCOMMIT", hide_parameters=True)
    try:
        with admin.connect() as conn:
            # PostgreSQL releases the lock when this connection ends, even in a crash.
            if not conn.exec_driver_sql(
                "SELECT pg_try_advisory_lock(hashtext(%s))", (name,)
            ).scalar_one():
                raise SystemExit(f"Another test run is using the database {name}.")
            _drop(conn, name)
            try:
                conn.exec_driver_sql(f"CREATE DATABASE {name} OWNER prozesswerk_owner")
                migrate(migrator.set(database=name))
                yield server.set(database=name)
            finally:
                _drop(conn, name)
    finally:
        admin.dispose()


def main() -> int:
    """Run pytest on the temporary database and return its exit status."""
    roles = ("ADMIN", "MIGRATOR", "RUNTIME", "READER")
    if len({os.environ.get(f"PROZESSWERK_DB_{role}_PASSWORD") for role in roles}) > 1:
        raise SystemExit(
            "The tests need one password for all four logins of the development "
            "server. Set the PROZESSWERK_DB_*_PASSWORD variables as in env.example."
        )
    with temporary_database(database_name(current_branch())) as url:
        env = os.environ | {
            "PROZESSWERK_TEST_DATABASE_URL": url.render_as_string(hide_password=False)
        }
        return subprocess.run(
            [sys.executable, "-m", "pytest", *sys.argv[1:]],
            check=False,
            cwd=ROOT,
            env=env,
        ).returncode


if __name__ == "__main__":
    sys.exit(main())
