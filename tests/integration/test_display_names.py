"""Display names of local accounts: who may change them, validation and retries."""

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
from prozesswerk.db.identity import Identity, User

pytestmark = pytest.mark.story("US-AUTH-09")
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
    """An administrator, two local account holders and an identity-provider user."""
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


async def _rename(
    http: httpx2.AsyncClient,
    actor: dict,
    user: UUID,
    name: str,
    *,
    key: UUID | None = None,
) -> httpx2.Response:
    return await http.post(
        f"users/{user}/display-name",
        json={"display_name": name},
        headers={
            "Authorization": f"Bearer {actor['access_token']}",
            "Idempotency-Key": str(key or uuid4()),
        },
    )


def _events(app_database: Engine) -> list[SystemEvent]:
    with Session(app_database) as db:
        return list(
            db.exec(
                select(SystemEvent).where(
                    SystemEvent.type == SystemEventType.DisplayNameChanged
                )
            )
        )


def _name(app_database: Engine, user: UUID) -> str:
    with Session(app_database) as db:
        return db.get_one(User, user).display_name


def test_holder_changes_own_name_and_the_change_is_recorded(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            joe = await _login(http, "joe", OLD)
            response = await _rename(http, joe, people["joe"], "Joe Bloggs")
            assert response.status_code == 204, response.text
            assert response.headers["cache-control"] == "no-store"

    asyncio.run(exercise())
    assert _name(app_database, people["joe"]) == "Joe Bloggs"
    assert [(event.actor, event.payload) for event in _events(app_database)] == [
        (
            str(people["joe"]),
            {
                "user_id": str(people["joe"]),
                "old_display_name": "joe",
                "new_display_name": "Joe Bloggs",
            },
        )
    ]


def test_administrator_changes_any_local_name(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            admin = await _login(http, "sam", ADMIN)
            response = await _rename(http, admin, people["ann"], "Ann Lee")
            assert response.status_code == 204, response.text

    asyncio.run(exercise())
    assert _name(app_database, people["ann"]) == "Ann Lee"
    assert [(event.actor, event.payload) for event in _events(app_database)] == [
        (
            str(people["sam"]),
            {
                "user_id": str(people["ann"]),
                "old_display_name": "ann",
                "new_display_name": "Ann Lee",
            },
        )
    ]


def test_other_holders_and_identity_provider_accounts_are_refused(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            joe = await _login(http, "joe", OLD)
            admin = await _login(http, "sam", ADMIN)
            assert (
                await _rename(http, joe, people["ann"], "Ann Lee")
            ).status_code == 403
            assert (await _rename(http, joe, people["sam"], "Sam")).status_code == 403
            oidc = await _rename(http, admin, people["oidc"], "Renamed")
            assert oidc.status_code == 404
            assert (await _rename(http, admin, uuid4(), "Nobody")).status_code == 404

    asyncio.run(exercise())
    assert _events(app_database) == []
    assert _name(app_database, people["ann"]) == "ann"
    assert _name(app_database, people["oidc"]) == "oidc-only"


def test_name_is_trimmed_and_must_fit_the_bounds(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            admin = await _login(http, "sam", ADMIN)
            trimmed = await _rename(http, admin, people["ann"], "  Ann  ")
            assert trimmed.status_code == 204
            for refused in ("   ", "a" * 256, "Ann\x00", "\x00", "A\x00nn"):
                response = await _rename(http, admin, people["ann"], refused)
                assert response.status_code == 422, refused
                assert "\x00" not in response.text
            longest = await _rename(http, admin, people["ann"], "a" * 255)
            assert longest.status_code == 204

    asyncio.run(exercise())
    assert _name(app_database, people["ann"]) == "a" * 255


def test_control_and_invisible_characters_are_refused(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            admin = await _login(http, "sam", ADMIN)
            set_up = await _rename(http, admin, people["ann"], "Ann Lee")
            assert set_up.status_code == 204
            for refused in (
                "Ann\nLee",
                "Ann\tLee",
                "Ann\u202eeeL",
                "Ann\u200bLee",
                "\ufeffAnn",
                "\u200b",
            ):
                response = await _rename(http, admin, people["ann"], refused)
                assert response.status_code == 422, repr(refused)
                assert _name(app_database, people["ann"]) == "Ann Lee"
            accented = await _rename(http, admin, people["ann"], "Zoë O'Brien")
            assert accented.status_code == 204, accented.text

    asyncio.run(exercise())
    assert _name(app_database, people["ann"]) == "Zoë O'Brien"


def test_unchanged_name_records_nothing(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            admin = await _login(http, "sam", ADMIN)
            same = await _rename(http, admin, people["ann"], "ann")
            assert same.status_code == 204, same.text
            assert (
                await _rename(http, admin, people["ann"], " Ann ")
            ).status_code == 204
            assert (await _rename(http, admin, people["ann"], "Ann")).status_code == 204

    asyncio.run(exercise())
    assert [event.payload["new_display_name"] for event in _events(app_database)] == [
        "Ann"
    ]


def test_retry_with_the_same_key_does_not_rename_again(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            admin = await _login(http, "sam", ADMIN)
            key = uuid4()
            first = await _rename(http, admin, people["ann"], "Ann Lee", key=key)
            assert first.status_code == 204
            later = await _rename(http, admin, people["ann"], "Other")
            assert later.status_code == 204
            retry = await _rename(http, admin, people["ann"], "Ann Lee", key=key)
            assert retry.status_code == 204
            conflict = await _rename(http, admin, people["ann"], "Different", key=key)
            assert conflict.status_code == 409
            assert conflict.json()["type"] == problem_type("idempotency_conflict")

    asyncio.run(exercise())
    assert _name(app_database, people["ann"]) == "Other"
    assert len(_events(app_database)) == 2


def test_key_is_required_and_the_admin_list_shows_login_and_activity(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    async def exercise() -> None:
        async with _client(app_database) as http:
            admin = await _login(http, "sam", ADMIN)
            keyless = await http.post(
                f"users/{people['ann']}/display-name",
                json={"display_name": "Ann Lee"},
                headers={"Authorization": f"Bearer {admin['access_token']}"},
            )
            assert keyless.status_code == 422
            deactivated = await http.post(
                f"users/{people['ann']}/deactivate",
                json={"reason": "left the team"},
                headers={
                    "Authorization": f"Bearer {admin['access_token']}",
                    "Idempotency-Key": str(uuid4()),
                },
            )
            assert deactivated.status_code == 200
            listed = (
                await http.get(
                    "users",
                    headers={"Authorization": f"Bearer {admin['access_token']}"},
                )
            ).json()["items"]
            rows = {row["id"]: row for row in listed}
            assert set(rows[str(people["ann"])]) == {
                "id",
                "display_name",
                "is_active",
                "groups",
                "local_login",
            }
            assert rows[str(people["ann"])]["is_active"] is False
            assert rows[str(people["ann"])]["local_login"] is True
            assert rows[str(people["sam"])]["local_login"] is True
            assert rows[str(people["oidc"])]["local_login"] is False
            assert rows[str(people["oidc"])]["is_active"] is True

    asyncio.run(exercise())
