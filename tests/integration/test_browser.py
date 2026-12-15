"""Cookie sessions and browser request protections."""

import asyncio
from datetime import timedelta

import httpx2
from sqlalchemy import Engine
from sqlmodel import Session

from prozesswerk.api import create_app
from prozesswerk.auth.bootstrap import bootstrap

from .test_api import AUTH, CREDS, HEADERS, NOW, SESSIONS, URL


def test_cookie_session(app_database: Engine) -> None:
    with Session(app_database) as db, db.begin():
        uid = bootstrap(db, "jane", CREDS["password"], at=NOW)
    now = NOW
    app = create_app(app_database, AUTH, SESSIONS, clock=lambda: now)

    async def exercise() -> None:
        nonlocal now
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=URL
        ) as client:
            client.headers["X-Prozesswerk-Session"] = "cookie"
            assert (await client.post("local/login", json=CREDS)).status_code == 403
            client.headers.update(HEADERS)
            assert (await client.post("refresh")).status_code == 401
            login = await client.post("local/login", json=CREDS)
            assert login.status_code == 204 and not login.content
            assert login.headers["cache-control"] == "no-store"
            for cookie in login.headers.get_list("set-cookie"):
                assert all(
                    flag in cookie.lower()
                    for flag in ["httponly", "secure", "samesite=lax", "path=/"]
                )
                assert "domain=" not in cookie.lower()
            before = dict(client.cookies)
            assert set(before) == {"__Host-pw-access", "__Host-pw-refresh"}
            assert (await client.get("me")).json()["id"] == str(uid)
            assert (
                await client.get("me", headers={"Authorization": "Bearer bogus"})
            ).status_code == 401
            now += timedelta(minutes=5)
            assert (await client.get("me")).status_code == 401
            assert (
                await client.post("refresh", json={"refresh_token": "other"})
            ).status_code == 400
            assert (await client.post("refresh")).status_code == 204
            assert all(client.cookies[name] != token for name, token in before.items())
            assert (await client.get("me")).status_code == 200
            del client.headers["X-Prozesswerk-Request"]
            assert (await client.post("logout")).status_code == 403
            client.headers.update(HEADERS)
            assert (await client.post("logout")).status_code == 204
            assert not client.cookies
            assert (await client.get("me")).status_code == 401
            del client.headers["X-Prozesswerk-Session"]
            assert (await client.post("refresh")).status_code == 422
            assert (
                await client.post(
                    "local/login",
                    headers={"X-Prozesswerk-Session": "bogus"},
                    json=CREDS,
                )
            ).status_code == 422

    asyncio.run(exercise())
