"""Manage the disposable development database.

Run from the repository root:

    uv run --locked python -m scripts.db ACTION

Actions:

- init: start PostgreSQL with Docker Compose, then create roles and schema.
  Run it once.
- start: start the existing database and migrate it.
- migrate: start the existing database if needed, then apply pending migrations.
- seed: bootstrap the administrator, create the example team through the API,
  and create the scenario runs. Run it once on an empty installation.
- scenarios: create the scenario runs in an installation with a team. It does
  nothing if runs already exist.
- status: show the database state.
- stop: stop the database. Data is kept.
- reset: delete the database and its data after you type `reset`.

The database runs from `deploy/compose.dev.yaml`. Any Compose v2 engine works.
Podman Compose is used if it works, otherwise Docker Compose. Set `DOCKER_HOST`
if Docker's default socket is not yours.

This script never starts the API server. Write the server settings with
`init` or `start`, then in another shell run:

    set -a; . ./.dev/server.env; set +a
    uv run --locked fastapi dev --port 8002

The server settings include the session signing key. Keep `.dev/` private.
"""

import argparse
import asyncio
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from secrets import token_hex
from shlex import quote
from uuid import uuid4
from zipfile import ZipFile

import httpx2
from sqlmodel import Session

from prozesswerk.api.server import create_server
from prozesswerk.auth.bootstrap import AdministratorExists, bootstrap
from prozesswerk.db.engine import database_engine
from scripts.scenarios import populate

STATE = Path(".dev")
DB_NAME = "prozesswerk_dev"
PROJECT = "prozesswerk-dev"
COMPOSE_FILE = "deploy/compose.dev.yaml"


async def seed(password: str) -> None:
    """Bootstrap an empty installation and use the real API for all other writes."""
    engine = database_engine()
    try:
        with Session(engine) as db, db.begin():
            bootstrap(db, "admin", password, at=datetime.now(UTC))
    finally:
        engine.dispose()

    app = create_server()
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="https://example.org/api/v1/",
            headers={"X-Prozesswerk-Request": "1", "X-Prozesswerk-Session": "cookie"},
        ) as http,
    ):

        async def create(path: str, **fields: str) -> str:
            response = await http.post(
                path, json=fields, headers={"Idempotency-Key": str(uuid4())}
            )
            return response.raise_for_status().json()["id"]

        async def login(username: str) -> None:
            http.cookies.clear()
            (
                await http.post(
                    "auth/local/login",
                    json={"username": username, "password": password},
                )
            ).raise_for_status()

        await login("admin")
        users = {
            name: await create("users", username=name, password=password)
            for name in ("jane", "mary", "ben", "joe", "alice", "emily", "auditor")
        }
        for group, members in {
            "Designers": ["jane"],
            "Finance": ["mary", "ben"],
            "Auditors": ["auditor"],
        }.items():
            await create("groups", name=group)
            for member in members:
                (
                    await http.put(f"users/{users[member]}/local-groups/{group}")
                ).raise_for_status()
        await login("jane")
        root = Path("examples/team-signoff/bundle")
        archive = BytesIO()
        with ZipFile(archive, "w") as bundle:
            for path in root.rglob("*"):
                if path.is_file():
                    bundle.write(path, path.relative_to(root))
        (
            await http.post(
                "definitions",
                content=archive.getvalue(),
                headers={
                    "Content-Type": "application/zip",
                    "Idempotency-Key": str(uuid4()),
                },
            )
        ).raise_for_status()


def _compose_command() -> list[str]:
    """Return `podman compose` if it works here, otherwise `docker compose`."""
    for engine in ("podman", "docker"):
        if (
            shutil.which(engine)
            and subprocess.run(
                [engine, "compose", "version"], check=False, capture_output=True
            ).returncode
            == 0
        ):
            return [engine, "compose"]
    return ["docker", "compose"]


def _compose(*args: str, sql: str | None = None) -> str:
    """Run a Compose command for the development database and return its output."""
    environment = {
        **os.environ,
        "PWK_DB_NAME": DB_NAME,
        "PWK_DB_PASSWORD": (STATE / "postgres").read_text().strip(),
    }
    return subprocess.run(
        [*_compose_command(), "--project-name", PROJECT, "--file", COMPOSE_FILE, *args],
        input=sql,
        text=True,
        stdout=subprocess.PIPE,
        check=True,
        env=environment,
    ).stdout.strip()


def _url(role: str) -> str:
    password = (STATE / role).read_text().strip()
    return f"postgresql+psycopg://{role}:{password}@127.0.0.1:15433/{DB_NAME}"


SETTINGS = {
    "PROZESSWERK_SESSION__SESSION_TTL": "P1D",
    "PROZESSWERK_AUTH__LOCAL_ENABLED": "true",
    "PROZESSWERK_AUTH__LIMITS": '{"per_username":5,"per_ip":30,"window":"PT5M"}',
}


def _environment() -> dict[str, str]:
    """Return the engine settings for this database, with secrets read from .dev/."""
    return {
        "PROZESSWERK_DATABASE_URL": _url("runtime"),
        "PROZESSWERK_DATA_DATABASE_URL": _url("reader"),
        "PROZESSWERK_SESSION__SIGNING_KEY": (STATE / "key").read_text().strip(),
        **SETTINGS,
    }


def _write_server_env() -> None:
    """Write shell exports for `set -a; . ./.dev/server.env`.

    The file holds no secrets. Sourcing it reads them from the files in .dev/.
    """
    lines = [
        f'export PROZESSWERK_DATABASE_URL="postgresql+psycopg://runtime:$(cat {STATE}/runtime)@127.0.0.1:15433/{DB_NAME}"',
        f'export PROZESSWERK_DATA_DATABASE_URL="postgresql+psycopg://reader:$(cat {STATE}/reader)@127.0.0.1:15433/{DB_NAME}"',
        f'export PROZESSWERK_SESSION__SIGNING_KEY="$(cat {STATE}/key)"',
        *(f"export {name}={quote(value)}" for name, value in SETTINGS.items()),
    ]
    (STATE / "server.env").write_text("\n".join(lines) + "\n")


def _exists() -> bool:
    return _compose("ps", "--all", "--quiet", "postgres") != ""


def _running() -> bool:
    return _compose("ps", "--status", "running", "--quiet", "postgres") != ""


def _in_process() -> str:
    """Point this process at the database and return the shared password."""
    if not _running():
        raise SystemExit("Run scripts.db start first.")
    os.environ.update(_environment())
    return (STATE / "password").read_text().strip()


def _start_database() -> None:
    _compose("up", "--detach", "--wait", "postgres")


def _create_roles() -> None:
    sql = ""
    for role, grant in [
        ("migrator", "prozesswerk_owner"),
        ("runtime", "prozesswerk_app"),
        ("reader", "prozesswerk_data"),
    ]:
        password = (STATE / role).read_text().strip()
        sql += f"CREATE ROLE {grant} NOLOGIN; CREATE ROLE {role} LOGIN PASSWORD '{password}' IN ROLE {grant};\n"
    sql += """REVOKE CREATE ON SCHEMA public FROM PUBLIC;
    GRANT USAGE, CREATE ON SCHEMA public TO prozesswerk_owner;
    GRANT USAGE ON SCHEMA public TO prozesswerk_app, prozesswerk_data;"""
    _compose(
        "exec",
        "-T",
        "postgres",
        "psql",
        "-U",
        "postgres",
        "-d",
        DB_NAME,
        "-v",
        "ON_ERROR_STOP=1",
        "-1",
        "-f",
        "-",
        sql=sql,
    )


def _migrate() -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        env={**os.environ, "PROZESSWERK_DATABASE_URL": _url("migrator")},
        check=True,
    )


def _init() -> None:
    if _exists():
        raise SystemExit("The database exists. Run scripts.db start, or reset first.")
    for name in ("postgres", "password", "key"):
        (STATE / name).write_text(token_hex(32) + "\n")
    # The database tests log in as each role with the superuser's password.
    password = (STATE / "postgres").read_text()
    for role in ("runtime", "reader", "migrator"):
        (STATE / role).write_text(password)
    _start_database()
    _create_roles()
    _migrate()
    _write_server_env()


def _migrate_existing() -> None:
    if not _exists():
        raise SystemExit("Run scripts.db init first.")
    _start_database()
    _migrate()


def _start() -> None:
    _migrate_existing()
    _write_server_env()


def _seed() -> None:
    password = _in_process()
    try:
        asyncio.run(seed(password))
    except AdministratorExists:
        raise SystemExit(
            "An administrator already exists. Seed only an empty installation. "
            "To start over, run reset, then init and seed."
        ) from None
    _scenarios()


def _scenarios() -> None:
    created = asyncio.run(populate((STATE / "password").read_text().strip()))
    print("Scenario runs created." if created else "Scenario runs already exist.")


def _stop() -> None:
    if _exists():
        _compose("stop", "postgres")


def _reset() -> None:
    if input("Delete this development database? Type reset: ") != "reset":
        raise SystemExit("Cancelled.")
    if _exists():
        _compose("down", "--volumes")
    (STATE / "server.env").unlink(missing_ok=True)


def _status() -> None:
    if not _exists():
        state = "not created"
    else:
        state = "running" if _running() else "stopped"
    print("PostgreSQL 127.0.0.1:15433:", state)


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "init",
            "start",
            "migrate",
            "seed",
            "scenarios",
            "status",
            "stop",
            "reset",
        ],
    )
    action = parser.parse_args().action
    os.umask(0o077)
    STATE.mkdir(mode=0o700, exist_ok=True)
    for name in list(os.environ):
        if name.startswith("PROZESSWERK_"):
            del os.environ[name]
    match action:
        case "init":
            _init()
        case "start":
            _start()
        case "migrate":
            _migrate_existing()
        case "seed":
            _seed()
        case "scenarios":
            _in_process()
            _scenarios()
        case "status":
            _status()
        case "stop":
            _stop()
        case "reset":
            _reset()


if __name__ == "__main__":
    _main()
