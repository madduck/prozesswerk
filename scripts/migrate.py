"""Upgrade a database to the newest migration, as the login "migrator".

Run from the repository root:

    set -a; . ./env.example; set +a
    uv run --locked pwk_migrate

It needs two environment variables. PROZESSWERK_DATABASE_URL names the server
and the database. PROZESSWERK_DB_MIGRATOR_PASSWORD replaces the login in it.
"""

import argparse
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from prozesswerk.db.engine import SCHEMA_HEAD, database_engine

ROOT = Path(__file__).resolve().parents[1]


def login_url(username: str, password_variable: str) -> URL:
    """Return PROZESSWERK_DATABASE_URL with another login.

    Raises:
        SystemExit: A variable is missing, or the URL is not valid.
    """
    try:
        url = make_url(os.environ["PROZESSWERK_DATABASE_URL"])
        password = os.environ[password_variable]
    except KeyError as exc:
        raise SystemExit(f"{exc.args[0]} is not set. See env.example.") from None
    except ArgumentError:
        # The error of the parser repeats the URL, which holds a password.
        raise SystemExit("PROZESSWERK_DATABASE_URL is not a valid URL.") from None
    return url.set(username=username, password=password)


def migrate(url: URL) -> None:
    """Run every migration that the database lacks, in one transaction."""
    engine = database_engine(SecretStr(url.render_as_string(hide_password=False)))
    config = Config(ROOT / "alembic.ini")
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
    finally:
        engine.dispose()


def main() -> None:
    """Migrate the database that the environment names."""
    argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    ).parse_args()
    target = login_url("migrator", "PROZESSWERK_DB_MIGRATOR_PASSWORD")
    migrate(target)
    print(f"Database {target.database} is at migration {SCHEMA_HEAD}.")


if __name__ == "__main__":
    main()
