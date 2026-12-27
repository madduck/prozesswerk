"""List the definitions a caller may start, and agree with the start check."""

import asyncio
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import uuid4
from zipfile import ZipFile

import httpx2
import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.api import create_app
from prozesswerk.auth.tokens import issue_access
from prozesswerk.db.identity import Group, GroupMembership, Identity, Source, User

from .test_api import AUTH, HEADERS, NOW, SESSIONS

_EXAMPLE = Path("examples/team-signoff/bundle/process.bpmn").read_text(encoding="utf-8")
_RULE = '<pw:startRule kind="person" ref="jane"/>'
_EMPTY = '<pw:participant name="empty" group="Empty"/>'


def _bundle(
    *,
    name: str = "Team sign-off",
    rule: str = _RULE,
    actors: str = _EMPTY,
    variant: str,
) -> bytes:
    """Build a bundle from the example; the variant comment makes each upload new."""
    xml = (
        _EXAMPLE.replace(_RULE, rule)
        .replace('name="Team sign-off"', f'name="{name}"')
        .replace("</pw:participants>", f"{actors}</pw:participants>")
        .replace("<definitions ", f"<!-- {variant} --><definitions ", 1)
    )
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", xml)
    return data.getvalue()


class _Api:
    """Send requests as a named user, each in a fresh application instance."""

    def __init__(self, engine: Engine, users: dict[str, User]) -> None:
        self.engine = engine
        self.users = users

    def __call__(
        self,
        name: str,
        method: str,
        path: str,
        status: int = 200,
        *,
        body: dict[str, object] | None = None,
        upload: bytes | None = None,
    ) -> dict[str, Any]:
        token = issue_access(SESSIONS, self.users[name].id, uuid4(), at=NOW)
        headers = {
            **HEADERS,
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": str(uuid4()),
        }
        app = create_app(self.engine, AUTH, SESSIONS, clock=lambda: NOW)

        async def send() -> httpx2.Response:
            async with httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app),
                base_url="https://example.org/api/v1/",
                headers=headers,
            ) as client:
                if upload is not None:
                    return await client.post(
                        path,
                        content=upload,
                        headers={"Content-Type": "application/zip"},
                    )
                return await client.request(method, path, json=body)

        response = asyncio.run(send())
        assert response.status_code == status, response.text
        return response.json() if response.content else {}


@pytest.fixture
def api(app_database: Engine) -> _Api:
    """Create the people and groups the example process names."""
    names = ["jane", "joe", "alice", "emily", "ben"]
    users = {name: User(display_name=name) for name in names}
    with Session(app_database, expire_on_commit=False) as db, db.begin():
        designers, finance, empty, starters = (
            Group(name=name) for name in ("Designers", "Finance", "Empty", "Starters")
        )
        db.add_all([designers, finance, empty, starters, *users.values()])
        db.flush()
        for name, user in users.items():
            db.add(Identity(user_id=user.id, provider="local", subject=name))
        db.add_all(
            [
                GroupMembership(
                    user_id=users["jane"].id, group_id=designers.id, source=Source.local
                ),
                GroupMembership(
                    user_id=users["ben"].id, group_id=finance.id, source=Source.local
                ),
            ]
        )
    return _Api(app_database, users)


def test_startable_listing_agrees_with_the_start_rule(api: _Api) -> None:
    """`startable=true` lists what `start` admits, latest versions only."""
    person = api("jane", "POST", "definitions", upload=_bundle(variant="person"))
    group = api(
        "jane",
        "POST",
        "definitions",
        upload=_bundle(
            name="Starters only",
            rule='<pw:startRule kind="group" ref="starters"/>',
            actors=_EMPTY + '<pw:participant name="starters" group="Starters"/>',
            variant="group",
        ),
    )

    def listed(name: str) -> set[str]:
        items = api(name, "GET", "definitions?startable=true&limit=50")["items"]
        return {item["id"] for item in items}

    assert listed("jane") == {person["id"]}
    assert listed("ben") == set()
    api("ben", "POST", "runs", 403, body={"definition_id": group["id"]})

    with Session(api.engine, expire_on_commit=False) as db, db.begin():
        starters = db.exec(select(Group).where(Group.name == "Starters")).one()
        db.add(
            GroupMembership(
                user_id=api.users["ben"].id, group_id=starters.id, source=Source.local
            )
        )
    assert listed("ben") == {group["id"]}
    api("ben", "POST", "runs", body={"definition_id": group["id"]})

    second = api("jane", "POST", "definitions", upload=_bundle(variant="second"))
    assert second["version"] == 2
    assert listed("jane") == {second["id"]}
    everything = api("jane", "GET", "definitions?limit=50")["items"]
    assert person["id"] in {item["id"] for item in everything}
    api("jane", "POST", "runs", 409, body={"definition_id": person["id"]})
