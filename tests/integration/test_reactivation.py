"""Reactivating an account restores sign-in, not its ended sessions."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx2
import pytest
from pydantic import SecretBytes
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.api import create_app
from prozesswerk.api.problems import problem_type
from prozesswerk.auth.administration import create_local_user
from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.config.auth import AuthConfig, LoginLimits
from prozesswerk.config.session import SessionConfig
from prozesswerk.db.audit import SystemEvent, SystemEventType
from prozesswerk.db.identity import User

pytestmark = pytest.mark.story("US-AUTH-08")
NOW = datetime(2026, 12, 21, 9, tzinfo=UTC)
URL = "https://example.org/api/v1/"
HEADERS = {"X-Prozesswerk-Request": "1"}
SESSIONS = SessionConfig(
    signing_key=SecretBytes(b"test-only-" * 4), session_ttl=timedelta(days=1)
)
AUTH = AuthConfig(
    local_enabled=True,
    limits=LoginLimits(per_username=10, per_ip=50, window=timedelta(minutes=5)),
)
ADMIN = "sam-admin-passphrase"
OLD = "old-passphrase-for-tests"


@pytest.fixture
def people(app_database: Engine) -> dict[str, UUID]:
    """An administrator and two local account holders."""
    with Session(app_database) as db, db.begin():
        sam = bootstrap(db, "sam", ADMIN, at=NOW)
        joe = create_local_user(db, sam, "joe", OLD, at=NOW).id
        ann = create_local_user(db, sam, "ann", OLD, at=NOW).id
        return {"sam": sam, "joe": joe, "ann": ann}


def _client(app_database: Engine) -> httpx2.AsyncClient:
    app = create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)
    return httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url=URL, headers=HEADERS
    )


async def _login(http: httpx2.AsyncClient, username: str, password: str) -> dict:
    response = await http.post(
        "auth/local/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _send(
    http: httpx2.AsyncClient,
    actor: dict,
    path: str,
    body: dict | None = None,
    *,
    key: UUID | None = None,
) -> httpx2.Response:
    headers = {"Authorization": f"Bearer {actor['access_token']}"}
    if key is not None:
        headers["Idempotency-Key"] = str(key)
    return await http.post(path, json=body, headers=headers)


async def _deactivate(
    http: httpx2.AsyncClient, admin: dict, user: UUID
) -> httpx2.Response:
    return await _send(
        http,
        admin,
        f"users/{user}/deactivate",
        {"reason": "left the team"},
        key=uuid4(),
    )


async def _reactivate(
    http: httpx2.AsyncClient, actor: dict, user: UUID, key: UUID | None = None
) -> httpx2.Response:
    return await _send(http, actor, f"users/{user}/reactivate", key=key or uuid4())


def _reactivation_events(app_database: Engine) -> list[SystemEvent]:
    with Session(app_database) as db:
        return list(
            db.exec(
                select(SystemEvent).where(
                    SystemEvent.type == SystemEventType.UserReactivated
                )
            )
        )


def test_reactivated_account_signs_in_again_and_old_sessions_stay_ended(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            admin = await _login(http, "sam", ADMIN)
            old = await _login(http, "joe", OLD)
            assert (await _deactivate(http, admin, people["joe"])).status_code == 200
            refused = await http.post(
                "auth/local/login", json={"username": "joe", "password": OLD}
            )
            assert refused.status_code == 401
            response = await _reactivate(http, admin, people["joe"])
            assert response.status_code == 204, response.text
            assert response.headers["cache-control"] == "no-store"
            await _login(http, "joe", OLD)
            ended = await http.post(
                "auth/refresh", json={"refresh_token": old["refresh_token"]}
            )
            assert ended.status_code == 401

    asyncio.run(exercise())
    events = _reactivation_events(app_database)
    assert [(event.actor, event.payload) for event in events] == [
        (str(people["sam"]), {"user_id": str(people["joe"])})
    ]
    with Session(app_database) as db:
        assert db.get_one(User, people["joe"]).is_active


def test_repeated_call_and_active_account_change_nothing(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            admin = await _login(http, "sam", ADMIN)
            active = await _reactivate(http, admin, people["ann"])
            assert active.status_code == 204, active.text
            assert (await _deactivate(http, admin, people["joe"])).status_code == 200
            assert (await _reactivate(http, admin, people["joe"])).status_code == 204
            again = await _reactivate(http, admin, people["joe"])
            assert again.status_code == 204, again.text

    asyncio.run(exercise())
    events = _reactivation_events(app_database)
    assert [event.payload for event in events] == [{"user_id": str(people["joe"])}]


def test_retry_with_the_same_key_returns_the_first_response(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            admin = await _login(http, "sam", ADMIN)
            assert (await _deactivate(http, admin, people["joe"])).status_code == 200
            key = uuid4()
            first = await _reactivate(http, admin, people["joe"], key)
            assert first.status_code == 204
            retry = await _reactivate(http, admin, people["joe"], key)
            assert retry.status_code == 204
            conflict = await _reactivate(http, admin, people["ann"], key)
            assert conflict.status_code == 409
            assert conflict.json()["type"] == problem_type("idempotency_conflict")

    asyncio.run(exercise())
    assert len(_reactivation_events(app_database)) == 1


def test_only_administrators_reactivate_known_accounts(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            admin = await _login(http, "sam", ADMIN)
            ann = await _login(http, "ann", OLD)
            assert (await _deactivate(http, admin, people["ann"])).status_code == 200
            refused = await _reactivate(http, ann, people["ann"])
            assert refused.status_code == 403
            missing = await _reactivate(http, admin, uuid4())
            assert missing.status_code == 404
            keyless = await http.post(
                f"users/{people['ann']}/reactivate",
                headers={"Authorization": f"Bearer {admin['access_token']}"},
            )
            assert keyless.status_code == 422

    asyncio.run(exercise())
    assert _reactivation_events(app_database) == []
    with Session(app_database) as db:
        assert not db.get_one(User, people["ann"]).is_active
