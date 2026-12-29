"""Editors download deployed bundles; administrators delete groups (ADR-0084)."""

import asyncio
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZipFile

import httpx2
import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.api import create_app
from prozesswerk.api.problems import problem_type
from prozesswerk.auth.tokens import issue_access
from prozesswerk.db.audit import SystemEvent, SystemEventType
from prozesswerk.db.identity import (
    Group,
    GroupMembership,
    Identity,
    Source,
    User,
)

from .test_api import AUTH, HEADERS, NOW, SESSIONS

BUNDLE = Path("examples/team-signoff/bundle")


def _archive() -> bytes:
    archive = BytesIO()
    with ZipFile(archive, "w") as bundle:
        for path in BUNDLE.rglob("*"):
            if path.is_file():
                bundle.writestr(path.relative_to(BUNDLE).as_posix(), path.read_bytes())
    return archive.getvalue()


@pytest.mark.story("US-DIS-07")
@pytest.mark.story("US-OPS-03")
def test_downloads_and_group_deletion(app_database: Engine) -> None:
    names = ["jane", "mary", "ben", "joe", "alice", "emily", "ops"]
    users = {name: User(display_name=name) for name in names}
    designers, finance, temp = (
        Group(name="Designers"),
        Group(name="Finance"),
        Group(name="Temporary"),
    )
    with Session(app_database, expire_on_commit=False) as db, db.begin():
        admins = db.exec(select(Group).where(Group.name == "Administrators")).one()
        db.add_all([designers, finance, temp, *users.values()])
        db.flush()
        for name, user in users.items():
            db.add(Identity(user_id=user.id, provider="local", subject=name))
        for name, group in (
            ("jane", designers),
            ("mary", finance),
            ("ben", finance),
            ("ops", finance),
            ("ops", admins),
            ("ben", temp),
        ):
            db.add(
                GroupMembership(
                    user_id=users[name].id, group_id=group.id, source=Source.local
                )
            )
        db.add(
            GroupMembership(
                user_id=users["joe"].id, group_id=temp.id, source=Source.oidc
            )
        )

    async def request(
        name: str, method: str, path: str, **kwargs: object
    ) -> httpx2.Response:
        token = issue_access(SESSIONS, users[name].id, uuid4(), at=NOW)
        headers = {
            **HEADERS,
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": str(uuid4()),
        }
        app = create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="https://example.org/api/v1/",
            headers=headers,
        ) as client:
            if method == "upload":
                return await client.post(
                    "definitions",
                    content=_archive(),
                    headers={"Content-Type": "application/zip"},
                )
            return await client.request(method, path, **kwargs)

    async def exercise() -> UUID:
        deployed = await request("jane", "upload", "")
        assert deployed.status_code == 200, deployed.text
        definition = deployed.json()["id"]

        process = await request("ops", "get", f"definitions/{definition}/xml")
        assert process.status_code == 200
        assert process.headers["content-type"].startswith("application/xml")
        assert process.headers["x-content-type-options"] == "nosniff"
        assert process.content == (BUNDLE / "process.bpmn").read_bytes()
        assert (
            await request("jane", "get", f"definitions/{definition}/xml")
        ).content == process.content
        assert (
            await request("mary", "get", f"definitions/{definition}/xml")
        ).content == process.content
        assert (
            await request("ops", "get", f"definitions/{uuid4()}/xml")
        ).status_code == 404

        bundle = await request("ops", "get", f"definitions/{definition}/bundle")
        assert bundle.status_code == 200
        assert bundle.headers["content-type"] == "application/zip"
        with ZipFile(BytesIO(bundle.content)) as archive:
            assert sorted(archive.namelist()) == sorted(
                p.relative_to(BUNDLE).as_posix()
                for p in BUNDLE.rglob("*")
                if p.is_file()
            )
            assert (
                archive.read("process.bpmn") == (BUNDLE / "process.bpmn").read_bytes()
            )
        assert (
            await request("mary", "get", f"definitions/{definition}/bundle")
        ).status_code == 403
        assert (
            await request("ops", "get", f"definitions/{uuid4()}/bundle")
        ).status_code == 404

        assert (await request("mary", "delete", "groups/Temporary")).status_code == 403
        refused = await request("ops", "delete", "groups/Administrators")
        assert refused.status_code == 409
        assert refused.json()["type"] == problem_type("group_protected")
        in_use = await request("ops", "delete", "groups/Finance")
        assert in_use.status_code == 409
        assert in_use.json()["type"] == problem_type("group_in_use")
        assert (await request("ops", "delete", "groups/Nowhere")).status_code == 404
        assert (await request("ops", "delete", "groups/Temporary")).json() == {
            "changed": True
        }
        listed = (await request("ops", "get", "groups")).json()["items"]
        assert "Temporary" not in [group["name"] for group in listed]
        return UUID(definition)

    asyncio.run(exercise())
    with Session(app_database) as db:
        assert (
            db.exec(select(Group).where(Group.name == "Temporary")).one_or_none()
            is None
        )
        assert (
            db.exec(
                select(GroupMembership).where(GroupMembership.group_id == temp.id)
            ).all()
            == []
        )
        event = db.exec(
            select(SystemEvent).where(SystemEvent.type == SystemEventType.GroupDeleted)
        ).one()
        assert event.payload == {"group_id": str(temp.id)}
