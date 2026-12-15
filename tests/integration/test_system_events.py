"""Read the immutable system log in stable, administrator-only pages."""

import asyncio
from datetime import timedelta
from uuid import UUID

import httpx2
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.api.schemas import AuditEntry
from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.auth.tokens import issue_access
from prozesswerk.db.audit import SystemEvent, SystemEventType
from prozesswerk.db.identity import GroupMembership, User

from .test_api import NOW, SESSIONS, _transport


def test_normalise_audit_times() -> None:
    entry = AuditEntry.model_validate(
        {
            "id": UUID(int=1),
            "type": "AdminBootstrapped",
            "actor": "runtime",
            "occurred_at": "2026-12-15T13:00:00+01:00",
            "payload": {},
            "schema_version": 1,
        }
    )
    assert entry.model_dump(mode="json")["occurred_at"] == "2026-12-15T12:00:00Z"


def test_system_log_permissions_and_paging(app_database: Engine) -> None:
    with Session(app_database) as db, db.begin():
        admin = bootstrap(db, "jane", "test-only", at=NOW - timedelta(days=1))
        other = User(display_name="Joe")
        db.add(other)
        uid = other.id
        for i in [3, 1, 2]:
            db.add(
                SystemEvent(
                    id=UUID(int=i),
                    type=SystemEventType.SessionRevoked,
                    actor=str(admin),
                    occurred_at=NOW,
                    payload={
                        "reason": "device lost",
                        "user_id": str(uid),
                        "session_id": str(UUID(int=i)),
                    },
                )
            )
    url = "https://example.org/api/v1/system-events"

    def auth(user: UUID) -> dict[str, str]:
        return {
            "Authorization": "Bearer "
            + issue_access(SESSIONS, user, UUID(int=42), at=NOW)
        }

    async def exercise() -> None:
        async with httpx2.AsyncClient(transport=_transport(app_database)) as client:
            assert (await client.get(url)).status_code == 401
            assert (await client.get(url, headers=auth(uid))).status_code == 403
            client.headers.update(auth(admin))
            for params in [
                {"limit": 0},
                {"limit": 201},
                {"cursor": "invalid"},
                {"cursor": str(UUID(int=999))},
            ]:
                assert (await client.get(url, params=params)).status_code == 422
            response = await client.get(url, params={"limit": 2})
            assert response.headers["cache-control"] == "no-store"
            page = response.json()
            assert [UUID(event["id"]).int for event in page["items"]] == [3, 2]
            assert page["items"][0]["actor"] == str(admin)
            assert page["items"][0]["payload"]["reason"] == "device lost"
            assert page["items"][0]["schema_version"] == 1
            assert page["items"][0]["occurred_at"] == "2026-12-15T12:00:00Z"
            with Session(app_database) as db, db.begin():
                db.add(
                    SystemEvent(
                        type=SystemEventType.SessionRevoked,
                        actor=str(admin),
                        occurred_at=NOW + timedelta(seconds=1),
                        payload={"reason": "another"},
                    )
                )
            params = {"cursor": page["next_cursor"], "limit": 2}
            after = (await client.get(url, params=params)).json()
            assert after["next_cursor"] is None
            assert UUID(after["items"][0]["id"]).int == 1
            assert after["items"][1]["type"] == "AdminBootstrapped"
            assert "test-only" not in str(after)
            with Session(app_database) as db, db.begin():
                db.delete(db.exec(select(GroupMembership)).one())
            assert (await client.get(url, params=params)).status_code == 403

    asyncio.run(exercise())
