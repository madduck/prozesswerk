"""Local password changes: who may change, sessions, limits and retries."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx2
import pytest
from argon2 import PasswordHasher
from pydantic import SecretBytes
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.api import create_app
from prozesswerk.auth.administration import create_local_user
from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.auth.provider import Federation
from prozesswerk.auth.tokens import issue_access
from prozesswerk.config.auth import AuthConfig, LoginLimits
from prozesswerk.config.session import SessionConfig
from prozesswerk.db.audit import SystemEvent, SystemEventType
from prozesswerk.db.identity import Identity, LocalCredential, User
from tests.security.test_provider import CONFIG

from .test_provider_credentials import KEYS

pytestmark = pytest.mark.story("US-AUTH-07")
NOW = datetime(2026, 12, 20, 9, tzinfo=UTC)
URL = "https://example.org/api/v1/"
HEADERS = {"X-Prozesswerk-Request": "1"}
SESSIONS = SessionConfig(
    signing_key=SecretBytes(b"test-only-" * 4), session_ttl=timedelta(days=1)
)
AUTH = AuthConfig(
    local_enabled=True,
    limits=LoginLimits(per_username=2, per_ip=50, window=timedelta(minutes=5)),
)
ADMIN = "sam-admin-passphrase"
OLD = "old-passphrase-for-tests"
NEW = "new-passphrase-for-tests"


@pytest.fixture
def people(app_database: Engine) -> dict[str, UUID]:
    """An administrator, a local account holder, and an identity-provider-only user."""
    with Session(app_database) as db, db.begin():
        sam = bootstrap(db, "sam", ADMIN, at=NOW)
        joe = create_local_user(db, sam, "joe", OLD, at=NOW).id
        ann = create_local_user(db, sam, "ann", OLD, at=NOW).id
        oidc = User(display_name="oidc-only")
        db.add(oidc)
        db.flush()
        db.add(
            Identity(user_id=oidc.id, provider="oidc:https://example.org", subject="o")
        )
        return {"sam": sam, "joe": joe, "ann": ann, "oidc": oidc.id}


def _client(app_database: Engine, auth: AuthConfig = AUTH) -> httpx2.AsyncClient:
    app = create_app(app_database, auth, SESSIONS, clock=lambda: NOW)
    return httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url=URL, headers=HEADERS
    )


async def _login(http: httpx2.AsyncClient, username: str, password: str) -> dict:
    response = await http.post(
        "auth/local/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _change(
    http: httpx2.AsyncClient,
    actor: dict,
    user: UUID,
    password: str,
    *,
    current: str | None = None,
    key: UUID | None = None,
) -> httpx2.Response:
    body: dict[str, str] = {"password": password}
    if current is not None:
        body["current_password"] = current
    return await http.post(
        f"users/{user}/password",
        json=body,
        headers={
            "Authorization": f"Bearer {actor['access_token']}",
            "Idempotency-Key": str(key or uuid4()),
        },
    )


def test_administrator_sets_password_and_ends_sessions(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            first = await _login(http, "joe", OLD)
            second = await _login(http, "joe", OLD)
            admin = await _login(http, "sam", ADMIN)
            response = await _change(http, admin, people["joe"], NEW)
            assert response.status_code == 204, response.text
            assert response.headers["cache-control"] == "no-store"
            assert (
                await http.post(
                    "auth/local/login", json={"username": "joe", "password": OLD}
                )
            ).status_code == 401
            await _login(http, "joe", NEW)
            for old in (first, second):
                refused = await http.post(
                    "auth/refresh", json={"refresh_token": old["refresh_token"]}
                )
                assert refused.status_code == 401

    asyncio.run(exercise())
    with Session(app_database) as db:
        changed = db.exec(
            select(SystemEvent).where(
                SystemEvent.type == SystemEventType.PasswordChanged
            )
        ).all()
        assert [(event.actor, event.payload) for event in changed] == [
            (str(people["sam"]), {"user_id": str(people["joe"])})
        ]
        revoked = db.exec(
            select(SystemEvent).where(
                SystemEvent.type == SystemEventType.SessionRevoked,
                SystemEvent.payload["reason"].as_string() == "password changed",
            )
        ).all()
        assert len(revoked) == 2


def test_holder_keeps_current_session_and_ends_others(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            current = await _login(http, "joe", OLD)
            other = await _login(http, "joe", OLD)
            response = await _change(http, current, people["joe"], NEW, current=OLD)
            assert response.status_code == 204, response.text
            kept = await http.post(
                "auth/refresh", json={"refresh_token": current["refresh_token"]}
            )
            assert kept.status_code == 200
            ended = await http.post(
                "auth/refresh", json={"refresh_token": other["refresh_token"]}
            )
            assert ended.status_code == 401
            await _login(http, "joe", NEW)

    asyncio.run(exercise())


def test_wrong_or_missing_current_password_is_refused_and_limited(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            joe = await _login(http, "joe", OLD)
            missing = await _change(http, joe, people["joe"], NEW)
            assert missing.status_code == 403
            for _ in range(2):
                wrong = await _change(http, joe, people["joe"], NEW, current="nope")
                assert wrong.status_code == 403
                assert wrong.json()["type"].endswith("/current_password_incorrect")
            limited = await _change(http, joe, people["joe"], NEW, current=OLD)
            assert limited.status_code == 429

    asyncio.run(exercise())
    with Session(app_database) as db:
        digest = db.get_one(LocalCredential, people["joe"]).password_hash
        assert PasswordHasher().verify(digest, OLD)
        changed = db.exec(
            select(SystemEvent).where(
                SystemEvent.type == SystemEventType.PasswordChanged
            )
        ).all()
        assert changed == []


def test_policy_permissions_and_missing_accounts(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            admin = await _login(http, "sam", ADMIN)
            joe = await _login(http, "joe", OLD)
            short = await _change(http, admin, people["joe"], "eleven-char")
            assert short.status_code == 422
            assert "eleven-char" not in short.text
            assert (await _change(http, joe, people["sam"], NEW)).status_code == 403
            assert (await _change(http, admin, uuid4(), NEW)).status_code == 404
            assert (await _change(http, admin, people["oidc"], NEW)).status_code == 404

    asyncio.run(exercise())


def test_retry_with_the_same_key_does_not_repeat_the_change(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            joe = await _login(http, "joe", OLD)
            key = uuid4()
            first = await _change(http, joe, people["joe"], NEW, current=OLD, key=key)
            assert first.status_code == 204
            # The current password is stale after the first attempt, yet the retry succeeds.
            retry = await _change(http, joe, people["joe"], NEW, current=OLD, key=key)
            assert retry.status_code == 204
            other = await _change(
                http, joe, people["joe"], "another-passphrase-here", key=key
            )
            assert other.status_code == 409
            assert other.json()["type"].endswith("/idempotency_conflict")
            admin = await _login(http, "sam", ADMIN)
            key = uuid4()
            assert (
                await _change(http, admin, people["joe"], NEW, key=key)
            ).status_code == 204
            elsewhere = await _change(http, admin, people["ann"], NEW, key=key)
            assert elsewhere.status_code == 409
            assert elsewhere.json()["type"].endswith("/idempotency_conflict")

    asyncio.run(exercise())


def test_route_is_absent_without_local_login(app_database: Engine) -> None:
    app = create_app(
        app_database,
        AuthConfig(),
        SESSIONS,
        clock=lambda: NOW,
        federation=Federation(provider=CONFIG, keys=KEYS),
    )
    assert "/api/v1/users/{user_id}/password" not in app.openapi()["paths"]


def test_request_without_a_client_address_is_refused(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    token = issue_access(SESSIONS, people["sam"], uuid4(), at=NOW)

    async def exercise() -> None:
        transport = httpx2.ASGITransport(
            app=create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)
        )
        transport.client = None
        async with httpx2.AsyncClient(
            transport=transport, base_url=URL, headers=HEADERS
        ) as http:
            response = await http.post(
                f"users/{people['joe']}/password",
                json={"password": NEW},
                headers={
                    "Authorization": f"Bearer {token}",
                    "Idempotency-Key": str(uuid4()),
                },
            )
            assert response.status_code == 400

    asyncio.run(exercise())


def test_me_reports_whether_the_account_has_a_local_password(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    app = create_app(
        app_database,
        AuthConfig(),
        SESSIONS,
        clock=lambda: NOW,
        federation=Federation(provider=CONFIG, keys=KEYS),
    )

    async def has_local_password(http: httpx2.AsyncClient, user: UUID) -> bool:
        token = issue_access(SESSIONS, user, uuid4(), at=NOW)
        response = await http.get(
            "auth/me", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200, response.text
        return response.json()["has_local_password"]

    async def exercise() -> None:
        async with _client(app_database) as http:
            assert await has_local_password(http, people["joe"]) is True
            assert await has_local_password(http, people["oidc"]) is False
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url=URL) as http:
            assert await has_local_password(http, people["joe"]) is False

    asyncio.run(exercise())
