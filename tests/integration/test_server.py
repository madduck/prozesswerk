"""Exercise the supported ASGI server on an isolated local socket."""

import asyncio
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2
import uvicorn
from fastapi import FastAPI
from sqlalchemy import Engine
from sqlmodel import Session

from prozesswerk.api import create_app
from prozesswerk.auth.bootstrap import bootstrap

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


def test_uvicorn_login(app_database: Engine) -> None:
    with Session(app_database) as db, db.begin():
        user_id = bootstrap(db, "jane", CREDS["password"], at=NOW)
    app = create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)

    async def exercise() -> None:
        async with (
            _serve(app) as host,
            httpx2.AsyncClient(
                base_url=f"http://{host}/api/v1/auth/", trust_env=False
            ) as client,
        ):
            login = await client.post("local/login", headers=HEADERS, json=CREDS)
            assert login.status_code == 200
            response = await client.get(
                "me",
                headers={"Authorization": "Bearer " + login.json()["access_token"]},
            )
            assert response.json()["id"] == str(user_id)

    asyncio.run(exercise())
