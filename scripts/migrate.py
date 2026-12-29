"""Upgrade a database to the newest migration, as the login "migrator".

Run from the repository root:

    set -a; . ./env.example; set +a
    uv run --locked pwk_migrate

PROZESSWERK_DB_HOST, _PORT, _NAME and _OPTIONS name the database, and
PROZESSWERK_DB_MIGRATOR_PASSWORD holds the password of the login.
"""

import argparse
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from pydantic import SecretStr, ValidationError
from sqlalchemy.engine import URL
from sqlalchemy.exc import ArgumentError

from prozesswerk.db.engine import SCHEMA_HEAD, database_engine, server_url

ROOT = Path(__file__).resolve().parents[1]


def login_url(username: str, password_variable: str) -> URL:
    """Address the configured database with a login that the engine does not use.

    Raises:
        SystemExit: A variable is missing, or the settings are not valid.
    """
    password = os.environ.get(password_variable)
    if not password:
        raise SystemExit(f"{password_variable} is not set. See env.example.")
    try:
        return server_url(username, SecretStr(password))
    except (ValidationError, ArgumentError, ValueError):
        # The parser's error repeats the URL, which can hold a password.
        raise SystemExit(
            "Check PROZESSWERK_DB_NAME and the other PROZESSWERK_DB_* variables. "
            "See env.example."
        ) from None


def migrate(url: URL) -> None:
    """Run every migration that the database lacks, in one transaction."""
    engine = database_engine(url)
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
