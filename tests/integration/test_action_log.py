"""Operator log lines for sign-ins and changes, without timer traffic."""

import asyncio
import logging

import httpx2
from sqlalchemy import Engine
from sqlmodel import Session

from prozesswerk.api import create_app
from prozesswerk.auth.bootstrap import bootstrap

from .test_api import AUTH, CREDS, HEADERS, NOW, SESSIONS, URL


def test_sign_in_and_changes_are_logged_with_their_actor(
    app_database: Engine, caplog: logging.LogCaptureFixture
) -> None:
    with Session(app_database) as db, db.begin():
        uid = bootstrap(db, "jane", CREDS["password"], at=NOW)
    app = create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)
    caplog.set_level(logging.INFO, logger="prozesswerk")

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=URL, headers=HEADERS
        ) as client:
            refused = await client.post(
                "local/login", json={**CREDS, "password": "wrong"}
            )
            assert refused.status_code == 401
            login = (await client.post("local/login", json=CREDS)).json()
            bearer = {"Authorization": f"Bearer {login['access_token']}"}
            assert (await client.get("me", headers=bearer)).status_code == 200
            refresh = {"refresh_token": login["refresh_token"]}
            assert (await client.post("refresh", json=refresh)).status_code == 200
            assert (await client.post("logout", headers=bearer)).status_code == 204

    asyncio.run(exercise())
    engine_lines = [
        r.getMessage() for r in caplog.records if r.name.startswith("prozesswerk")
    ]
    assert engine_lines == [
        "anonymous POST /api/v1/auth/local/login -> 401",
        f"User {uid} signed in with local.",
        "anonymous POST /api/v1/auth/local/login -> 200",
        f"{uid} POST /api/v1/auth/logout -> 204",
    ]
