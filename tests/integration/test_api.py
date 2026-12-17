"""Local login over the real ASGI transport."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx2
import pytest
from pydantic import SecretBytes
from sqlalchemy import Engine
from sqlmodel import Session

from prozesswerk.api import create_app
from prozesswerk.api.server import create_server
from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.auth.sessions import issue_local
from prozesswerk.auth.tokens import issue_access
from prozesswerk.config.auth import AuthConfig, LoginLimits
from prozesswerk.config.session import SessionConfig
from prozesswerk.db.identity import User

NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)
HEADERS = {"X-Prozesswerk-Request": "1"}
CREDS = {"username": "jane", "password": "only-for-tests"}
URL = "https://example.org/api/v1/auth/"


SESSIONS = SessionConfig(
    signing_key=SecretBytes(b"test-only-" * 4), session_ttl=timedelta(days=1)
)
AUTH = AuthConfig(
    local_enabled=True,
    limits=LoginLimits(per_username=3, per_ip=5, window=timedelta(minutes=1)),
)


def _transport(engine: Engine) -> httpx2.ASGITransport:
    app = create_app(engine, AUTH, SESSIONS, clock=lambda: NOW)
    return httpx2.ASGITransport(app=app)


def test_startup_requires_login_and_limits(postgres: Engine) -> None:
    for auth in (AuthConfig(), AuthConfig(local_enabled=True)):
        with pytest.raises(ValueError, match="local_login_and_limits_required"):
            create_app(postgres, auth, SESSIONS, clock=lambda: NOW)


def test_t07_request_boundaries(app_database: Engine) -> None:
    async def exercise() -> None:
        transport = _transport(app_database)
        transport.client = None
        async with httpx2.AsyncClient(
            transport=transport, base_url=URL, headers=HEADERS
        ) as client:
            assert (await client.post("local/login", json=CREDS)).status_code == 400
            response = await client.post(
                "refresh",
                content=b"x" * 70000,
                headers={"Content-Type": "application/json"},
            )
            assert response.status_code == 413
            token = issue_access(SESSIONS, UUID(int=7), UUID(int=8), at=NOW)
            assert (
                await client.get("me", headers={"Authorization": f"Bearer {token}"})
            ).status_code == 401

    asyncio.run(exercise())


@pytest.mark.parametrize("data_reader", [False, True])
def test_server_factory(
    app_database: Engine, monkeypatch: pytest.MonkeyPatch, data_reader: bool
) -> None:
    if data_reader:
        monkeypatch.setenv(
            "PROZESSWERK_DATA_DATABASE_URL",
            app_database.url.set(username="reader").render_as_string(
                hide_password=False
            ),
        )
    monkeypatch.setenv("PROZESSWERK_AUTH__LOCAL_ENABLED", "true")
    monkeypatch.setenv("PROZESSWERK_AUTH__LIMITS__PER_USERNAME", "3")
    monkeypatch.setenv("PROZESSWERK_AUTH__LIMITS__PER_IP", "5")
    monkeypatch.setenv("PROZESSWERK_AUTH__LIMITS__WINDOW", "PT1M")
    monkeypatch.setenv("PROZESSWERK_SESSION__SIGNING_KEY", "test-only-" * 4)
    monkeypatch.setenv("PROZESSWERK_SESSION__SESSION_TTL", "P1D")
    app = create_server()

    async def exercise() -> None:
        async with (
            app.router.lifespan_context(app),
            httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app), base_url=URL, headers=HEADERS
            ) as client,
        ):
            assert (await client.post("local/login", json=CREDS)).status_code == 401

    asyncio.run(exercise())


@pytest.mark.story("US-AUTH-04")
def test_repeated_revoke_preserves_new_sessions(app_database: Engine) -> None:
    with Session(app_database) as db, db.begin():
        admin = bootstrap(db, "jane", CREDS["password"], at=NOW)
        target = User(display_name="Joe")
        db.add(target)
        db.flush()
        uid = target.id
        first = issue_local(db, SESSIONS, uid, at=NOW)
        actor = issue_local(db, SESSIONS, admin, at=NOW)

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=_transport(app_database),
            base_url="https://example.org/api/v1/",
            headers=HEADERS,
        ) as client:
            path = f"users/{uid}/sessions/revoke"
            body = {"reason": "device lost"}
            client.headers["Authorization"] = f"Bearer {actor.access_token}"
            assert (await client.post(path, json=body)).status_code == 422
            client.headers["Idempotency-Key"] = "first-request"
            assert (
                await client.post(path, json={"reason": "device\x00lost"})
            ).status_code == 422
            assert (await client.post(path, json={"reason": " "})).status_code == 422
            other = {"Authorization": f"Bearer {first.access_token}"}
            assert (
                await client.post(path, json=body, headers=other)
            ).status_code == 403
            assert (await client.post(path, json=body)).json() == {"revoked": 1}
            assert (
                await client.post(
                    "auth/refresh", json={"refresh_token": first.refresh_token}
                )
            ).status_code == 401
            with Session(app_database) as db, db.begin():
                fresh = issue_local(db, SESSIONS, uid, at=NOW)
            assert (await client.post(path, json=body)).json() == {"revoked": 1}
            assert (
                await client.post(path, json={"reason": "another reason"})
            ).status_code == 409
            assert (
                await client.post(
                    "auth/refresh", json={"refresh_token": fresh.refresh_token}
                )
            ).status_code == 200
            client.headers["Idempotency-Key"] = "different-request"
            assert (
                await client.post(f"users/{UUID(int=0)}/sessions/revoke", json=body)
            ).status_code == 404

    asyncio.run(exercise())


def test_invalid_username_is_a_client_error(app_database: Engine) -> None:
    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=_transport(app_database), base_url=URL, headers=HEADERS
        ) as client:
            response = await client.post(
                "local/login", json={**CREDS, "username": "jane\x00extra"}
            )
            assert response.status_code == 422
            assert "username" in response.json()["fields"]
            assert CREDS["password"] not in response.text

    asyncio.run(exercise())


def test_local_session_over_http(app_database: Engine) -> None:
    with Session(app_database) as db, db.begin():
        uid = bootstrap(db, "jane", CREDS["password"], at=NOW)

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=_transport(app_database), base_url=URL, headers=HEADERS
        ) as client:
            login = await client.post("local/login", json=CREDS)
            assert login.status_code == 200
            assert login.headers["cache-control"] == "no-store"
            pair = login.json()
            bearer = {"Authorization": f"Bearer {pair['access_token']}"}
            me = await client.get("me", headers=bearer)
            assert me.status_code == 200
            assert UUID(me.json()["id"]) == uid
            assert me.json()["groups"] == ["Administrators"]
            assert me.json()["is_admin"] is True
            rotated = await client.post(
                "refresh", json={"refresh_token": pair["refresh_token"]}
            )
            assert rotated.status_code == 200
            for token in (pair["refresh_token"], rotated.json()["refresh_token"]):
                assert (
                    await client.post("refresh", json={"refresh_token": token})
                ).status_code == 401
            assert (await client.get("me", headers=bearer)).status_code == 200
            other = (await client.post("local/login", json=CREDS)).json()
            assert (
                await client.post(
                    "logout",
                    headers={"Authorization": f"Bearer {other['access_token']}"},
                )
            ).status_code == 204
            assert (
                await client.post(
                    "refresh", json={"refresh_token": other["refresh_token"]}
                )
            ).status_code == 401

    asyncio.run(exercise())


def test_t08_t11_t13_login_refusals(app_database: Engine) -> None:
    with Session(app_database) as db, db.begin():
        bootstrap(db, "jane", CREDS["password"], at=NOW)

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=_transport(app_database), base_url=URL
        ) as client:
            assert (
                await client.post("local/login?all=1", json=CREDS)
            ).status_code == 403
            assert (await client.get("me?token=bogus")).status_code == 401
            assert (
                await client.get("me", headers={"Authorization": "Bearer bogus"})
            ).status_code == 401
            assert (
                await client.get("me", headers={"Authorization": "Basic bogus"})
            ).status_code == 401
            client.headers.update(HEADERS)
            invalid = await client.post("local/login", json={"password": "sensitive"})
            assert invalid.status_code == 422
            assert "sensitive" not in invalid.text
            assert "username" in invalid.json()["fields"]
            errors = []
            for name in ["unknown", "jane", "jane", "jane"]:
                response = await client.post(
                    "local/login", json={"username": name, "password": "incorrect"}
                )
                assert response.status_code == 401
                assert response.headers["content-type"].startswith(
                    "application/problem+json"
                )
                errors.append(response.json())
            assert errors.count(errors[0]) == 4
            assert (await client.post("local/login", json=CREDS)).status_code == 429

    asyncio.run(exercise())
