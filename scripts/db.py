"""Manage the disposable development database.

Run from the repository root:

    uv run --locked python -m scripts.db ACTION

Actions:

- init: create the PostgreSQL container, roles and schema. Run it once.
- start: start the existing container and migrate it.
- migrate: start the existing container if needed, then apply pending migrations.
- seed: bootstrap the administrator, create the example team through the API,
  and create the scenario runs. Run it once on an empty installation.
- scenarios: create the scenario runs in an installation with a team. It does
  nothing if runs already exist.
- status: show the container state.
- stop: stop the container. Data is kept.
- reset: delete the container and its data after you type `reset`.

This script never starts the API server. Write the server settings with
`init` or `start`, then in another shell run:

    set -a; . ./.dev/server.env; set +a
    uv run --locked fastapi dev --port 8002

The server settings include the session signing key. Keep `.dev/` private.
"""

import argparse
import asyncio
import os
import subprocess
import sys
import time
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
CID = STATE / "container"
DB_NAME = "prozesswerk_dev"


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


def _podman(*args: str, sql: str | None = None) -> str:
    socket = f"unix://{os.environ['XDG_RUNTIME_DIR']}/podman/podman.sock"
    return subprocess.run(
        ["podman", "--remote", "--url", socket, *args],
        input=sql,
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    ).stdout.strip()


def _url(role: str) -> str:
    password = (STATE / role).read_text().strip()
    return f"postgresql+psycopg://{role}:{password}@127.0.0.1:15433/{DB_NAME}"


def _environment() -> dict[str, str]:
    """Return the engine settings for this database. The API server needs them."""
    return {
        "PROZESSWERK_DATABASE_URL": _url("runtime"),
        "PROZESSWERK_DATA_DATABASE_URL": _url("reader"),
        "PROZESSWERK_SESSION__SIGNING_KEY": (STATE / "key").read_text().strip(),
        "PROZESSWERK_SESSION__SESSION_TTL": "P1D",
        "PROZESSWERK_AUTH__LOCAL_ENABLED": "true",
        "PROZESSWERK_AUTH__LIMITS": '{"per_username":5,"per_ip":30,"window":"PT5M"}',
    }


def _write_server_env() -> None:
    """Write the server settings as shell exports for `set -a; . ./.dev/server.env`."""
    lines = [f"export {name}={quote(value)}" for name, value in _environment().items()]
    (STATE / "server.env").write_text("\n".join(lines) + "\n")


def _state() -> str:
    return _podman("inspect", "--format", "{{.State.Status}}", CID.read_text())


def _in_process() -> str:
    """Point this process at the database and return the shared password."""
    if not CID.exists() or _state() != "running":
        raise SystemExit("Run scripts.db start first.")
    os.environ.update(_environment())
    return (STATE / "password").read_text().strip()


def _wait_ready(cid: str) -> None:
    for _ in range(60):
        try:
            _podman(
                "exec",
                cid,
                "pg_isready",
                "-h",
                "127.0.0.1",
                "-U",
                "postgres",
                "-d",
                DB_NAME,
            )
            return
        except subprocess.CalledProcessError:
            time.sleep(0.5)
    raise SystemExit("PostgreSQL did not start.")


def _create_roles(cid: str) -> None:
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
    _podman(
        "exec",
        "-i",
        cid,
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
    if CID.exists():
        raise SystemExit("The database exists. Run scripts.db start, or reset first.")
    for name in ("postgres", "password", "key"):
        (STATE / name).write_text(token_hex(32) + "\n")
    # The database tests log in as each role with the superuser's password.
    password = (STATE / "postgres").read_text()
    for role in ("runtime", "reader", "migrator"):
        (STATE / role).write_text(password)
    os.environ["POSTGRES_PASSWORD"] = password.strip()
    cid = _podman(
        "run",
        "--pull=never",
        "-d",
        "-p",
        "127.0.0.1:15433:5432",
        "-e",
        "POSTGRES_PASSWORD",
        "-e",
        f"POSTGRES_DB={DB_NAME}",
        "docker.io/library/postgres:17",
    )
    CID.write_text(cid)
    del os.environ["POSTGRES_PASSWORD"]
    _wait_ready(cid)
    _create_roles(cid)
    _migrate()
    _write_server_env()


def _migrate_existing() -> None:
    if not CID.exists():
        raise SystemExit("Run scripts.db init first.")
    cid = CID.read_text()
    _podman("start", cid)
    _wait_ready(cid)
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
    if CID.exists():
        _podman("stop", CID.read_text())


def _reset() -> None:
    if input("Delete this development database? Type reset: ") != "reset":
        raise SystemExit("Cancelled.")
    if CID.exists():
        _podman("rm", "-f", "-v", CID.read_text())
        CID.unlink()
    (STATE / "server.env").unlink(missing_ok=True)


def _status() -> None:
    print("PostgreSQL 127.0.0.1:15433:", _state() if CID.exists() else "not created")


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
    if _podman("info", "--format", "{{.Host.Security.Rootless}}") != "true":
        raise SystemExit("Use rootless Podman.")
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
