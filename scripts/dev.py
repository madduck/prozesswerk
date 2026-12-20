"""Install the team example in the disposable development database."""

import argparse
import asyncio
import fcntl
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from secrets import token_hex
from uuid import uuid4
from zipfile import ZipFile

import httpx2
from sqlmodel import Session

from prozesswerk.api.server import create_server
from prozesswerk.auth.bootstrap import AdministratorExists, bootstrap
from prozesswerk.db.engine import database_engine
from scripts.scenarios import populate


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


IN_PROCESS = ("seed", "scenarios")
STATE = Path(".dev")
CID = STATE / "container"
STOP = STATE / "stop"
DB_NAME = "prozesswerk_dev"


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


def _start() -> None:
    fresh = not CID.exists()
    if fresh:
        for name in ("runtime", "reader", "migrator", "password", "key"):
            (STATE / name).write_text(token_hex(32) + "\n")
        os.environ["POSTGRES_PASSWORD"] = token_hex(32)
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
    else:
        cid = CID.read_text()
        _podman("start", cid)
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
            break
        except subprocess.CalledProcessError:
            time.sleep(0.5)
    else:
        raise SystemExit("PostgreSQL did not start.")
    if fresh:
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
    subprocess.run(
        ["alembic", "upgrade", "head"],
        env={**os.environ, "PROZESSWERK_DATABASE_URL": _url("migrator")},
        check=True,
    )


def _main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=["start", "seed", "scenarios", "stop", "status", "reset"],
    )
    action = parser.parse_args().action
    os.umask(0o077)
    STATE.mkdir(mode=0o700, exist_ok=True)
    federation_env: dict[str, str] = {}
    for name in list(os.environ):
        setting = name.upper()
        if setting.startswith("PROZESSWERK_"):
            value = os.environ.pop(name)
            if setting == "PROZESSWERK_FEDERATION" or setting.startswith(
                "PROZESSWERK_FEDERATION__"
            ):
                federation_env[name] = value
    if _podman("info", "--format", "{{.Host.Security.Rootless}}") != "true":
        raise SystemExit("Use rootless Podman.")
    if action == "status":
        print(
            "PostgreSQL 127.0.0.1:15433:",
            _podman("inspect", "--format", "{{.State.Status}}", CID.read_text())
            if CID.exists()
            else "not created",
        )
        try:
            ready = (
                httpx2.get(
                    "http://127.0.0.1:8001/readyz", trust_env=False, timeout=2
                ).status_code
                == 200
            )
        except httpx2.HTTPError:
            ready = False
        print("API 127.0.0.1:8001:", "ready" if ready else "unavailable")
        return
    if action == "stop":
        STOP.touch()
    with (STATE / "lock").open("a") as lock:
        if action not in IN_PROCESS:
            try:
                fcntl.flock(
                    lock, fcntl.LOCK_EX | (0 if action == "stop" else fcntl.LOCK_NB)
                )
            except BlockingIOError:
                raise SystemExit("Run ./dev stop first.") from None
        if action == "stop":
            if CID.exists():
                _podman("stop", CID.read_text())
            return
        if action == "reset" and CID.exists():
            if input("Delete this development database? Type reset: ") != "reset":
                raise SystemExit("Cancelled.")
            _podman("rm", "-f", "-v", CID.read_text())
            CID.unlink()
        if action not in IN_PROCESS:
            STOP.unlink(missing_ok=True)
            _start()
        elif (
            not CID.exists()
            or _podman("inspect", "--format", "{{.State.Status}}", CID.read_text())
            != "running"
        ):
            raise SystemExit("Run ./dev start first.")
        os.environ.update(
            PROZESSWERK_DATABASE_URL=_url("runtime"),
            PROZESSWERK_DATA_DATABASE_URL=_url("reader"),
            PROZESSWERK_SESSION__SIGNING_KEY=(STATE / "key").read_text().strip(),
            PROZESSWERK_SESSION__SESSION_TTL="P1D",
            PROZESSWERK_AUTH__LOCAL_ENABLED="true",
            PROZESSWERK_AUTH__LIMITS='{"per_username":5,"per_ip":30,"window":"PT5M"}',
        )
        if action == "seed":
            try:
                asyncio.run(seed((STATE / "password").read_text().strip()))
            except AdministratorExists:
                raise SystemExit(
                    "An administrator already exists. Seed only an empty installation."
                ) from None
            print(
                "Team installed. The shared development password is in .dev/password."
            )
            return
        if action == "scenarios":
            created = asyncio.run(populate((STATE / "password").read_text().strip()))
            print("Scenario runs created." if created else "Scenario runs exist.")
            return
        with subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "prozesswerk.api.server:create_server",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                "8001",
                "--no-access-log",
            ],
            env={**os.environ, **federation_env},
        ) as server:
            try:
                while server.poll() is None and not STOP.exists():
                    time.sleep(0.25)
            except KeyboardInterrupt:
                pass
            if server.poll() is None:
                server.terminate()
            elif server.returncode:
                raise SystemExit(server.returncode)


if __name__ == "__main__":
    _main()
