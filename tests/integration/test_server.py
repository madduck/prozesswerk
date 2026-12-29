"""Exercise the supported ASGI server on an isolated local socket."""

import asyncio
import logging
import socket
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx2
import pytest
import uvicorn
from fastapi import FastAPI
from sqlalchemy import Engine
from sqlmodel import Session

from prozesswerk.api import create_app
from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.db.identity import LocalCredential

from .test_api import AUTH, CREDS, HEADERS, NOW, SESSIONS


@asynccontextmanager
async def _serve(app: FastAPI) -> AsyncIterator[str]:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        server = uvicorn.Server(
            uvicorn.Config(app, access_log=False, log_config=None, proxy_headers=False)
        )
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            yield f"127.0.0.1:{listener.getsockname()[1]}"
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, timeout=5)


def test_uvicorn_login(app_database: Engine, caplog: pytest.LogCaptureFixture) -> None:
    with Session(app_database) as db, db.begin():
        user_id = bootstrap(db, "jane", CREDS["password"], at=NOW)
        digest = db.get(LocalCredential, user_id).password_hash
    secrets = [CREDS["password"], digest, "wrong-password-for-log-test"]
    caplog.set_level(logging.INFO)
    app = create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)

    async def exercise() -> None:
        async with (
            _serve(app) as host,
            httpx2.AsyncClient(
                base_url=f"http://{host}/api/v1/auth/", trust_env=False
            ) as client,
        ):
            refused = await client.post(
                "local/login", headers=HEADERS, json={**CREDS, "password": secrets[-1]}
            )
            assert refused.status_code == 401
            login = await client.post("local/login", headers=HEADERS, json=CREDS)
            assert login.status_code == 200
            response = await client.get(
                "me",
                headers={"Authorization": "Bearer " + login.json()["access_token"]},
            )
            assert response.json()["id"] == str(user_id)
            secrets.extend(login.json().values())
            renewed = await client.post(
                "refresh",
                headers=HEADERS,
                json={"refresh_token": login.json()["refresh_token"]},
            )
            assert renewed.status_code == 200
            secrets.extend(renewed.json().values())
            replay = await client.post(
                "refresh",
                headers=HEADERS,
                json={"refresh_token": login.json()["refresh_token"]},
            )
            assert replay.status_code == 401

    asyncio.run(exercise())
    assert "local/login" in caplog.text
    assert all(value not in caplog.text for value in secrets)
    assert "Authorization" not in caplog.text


def test_factory_logs_plain_lines(tmp_path: Path) -> None:
    # Without a TTY Uvicorn would not colour its output anyway, so this checks
    # the format. The database is unreachable: the server still starts, and its
    # own records must share the same plain format.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {
        "PROZESSWERK_SESSION_SIGNING_KEY": "test-only-" * 4,
        "PROZESSWERK_LOCALAUTH_ENABLED": "true",
        "PROZESSWERK_DATABASE_URL": "postgresql+psycopg://test@127.0.0.1:1/test",
    }
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "prozesswerk.api.server:create_server",
        "--factory",
        "--port",
        str(port),
    ]
    lines: list[str] = []
    with subprocess.Popen(
        command, env=env, stderr=subprocess.PIPE, text=True, cwd=tmp_path
    ) as server:
        assert server.stderr is not None
        for line in server.stderr:
            lines.append(line.rstrip("\n"))
            if "Application startup complete." in line:
                break
        # Shutdown waits for the unreachable database, so do not wait for it.
        server.kill()
    assert "INFO uvicorn.error Application startup complete." in lines
    assert "WARNING prozesswerk.api.server Webhooks are off" in " ".join(lines)
    assert not any("\x1b" in line for line in lines)
