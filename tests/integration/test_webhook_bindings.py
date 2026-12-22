"""Administrators bind declared webhooks to endpoints over the API (ADR-0093)."""

import asyncio
from datetime import timedelta
from io import BytesIO
from uuid import UUID, uuid4
from zipfile import ZipFile

import httpx2
import pytest
from sqlalchemy import Engine, func
from sqlmodel import Session, select

from prozesswerk.api import create_app
from prozesswerk.api.problems import problem_type
from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.auth.tokens import issue_access
from prozesswerk.config.auth import AuthConfig, LoginLimits
from prozesswerk.db.definitions import Definition
from prozesswerk.db.identity import Group, GroupMembership, Source, User
from prozesswerk.db.notifications import WebhookBinding
from prozesswerk.notifications.bindings import open_secret
from prozesswerk.processes.deployment import deploy
from tests.integration.test_api import CREDS, HEADERS, NOW, SESSIONS

from .test_provider_credentials import KEYS

AUTH = AuthConfig(
    local_enabled=True,
    limits=LoginLimits(per_username=3, per_ip=5, window=timedelta(minutes=1)),
)
_ANSWERS = {
    "example.org": ["93.184.216.34"],
    "internal.example.org": ["10.0.0.5"],
}
_DRAFT = b"""<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
  xmlns:pw="https://prozesswerk.example/ns">
  <process id="draft" name="Draft">
    <extensionElements>
      <pw:participants><pw:participant name="author" person="jane"/></pw:participants>
      <pw:startRule kind="person" ref="author"/>
      <pw:webhook name="finance" events="RunStarted"/>
    </extensionElements>
    <startEvent id="start"/>
    <sequenceFlow id="a" sourceRef="start" targetRef="write"/>
    <userTask id="write"><extensionElements>
      <pw:actor source="participant" ref="author"/>
    </extensionElements></userTask>
    <sequenceFlow id="b" sourceRef="write" targetRef="end"/>
    <endEvent id="end"/>
  </process>
</definitions>"""


def _with_webhooks(count: int) -> bytes:
    """Return the draft process declaring `count` webhooks, hook-00 onward."""
    hooks = "".join(
        f'<pw:webhook name="hook-{n:02d}" events="RunStarted"/>' for n in range(count)
    )
    return _DRAFT.replace(
        b'<pw:webhook name="finance" events="RunStarted"/>', hooks.encode()
    )


def _resolve(host: str) -> list[str]:
    return _ANSWERS[host]


def _transport(engine: Engine) -> httpx2.ASGITransport:
    app = create_app(
        engine,
        AUTH,
        SESSIONS,
        clock=lambda: NOW,
        secrets=KEYS,
        resolver=_resolve,
    )
    return httpx2.ASGITransport(app=app)


def _setup(engine: Engine, document: bytes = _DRAFT) -> tuple[UUID, UUID]:
    """Deploy a designed process as an administrator, and return the two users."""
    data = BytesIO()
    with ZipFile(data, "w") as bundle:
        bundle.writestr("process.bpmn", document)
    with Session(engine) as db, db.begin():
        admin = bootstrap(db, "jane", CREDS["password"], at=NOW)
        designers = Group(name="Designers")
        db.add(designers)
        db.flush()
        db.add(
            GroupMembership(group_id=designers.id, user_id=admin, source=Source.local)
        )
        member = User(display_name="Joe")
        db.add(member)
        db.flush()
        deploy(db, admin, data.getvalue(), uuid4(), NOW, timedelta(hours=1))
        return admin, member.id


@pytest.mark.parametrize("configured", [False, True])
def test_binding_routes_need_the_secrets_ring_only(
    app_database: Engine, configured: bool
) -> None:
    admin, _ = _setup(app_database)
    app = create_app(
        app_database,
        AUTH,
        SESSIONS,
        clock=lambda: NOW,
        secrets=KEYS if configured else None,
    )
    headers = {
        "Authorization": f"Bearer {issue_access(SESSIONS, admin, uuid4(), at=NOW)}"
    }

    async def exercise() -> int:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="https://example.org/api/v1/",
            headers={**HEADERS, **headers},
        ) as client:
            return (await client.get("webhook-bindings")).status_code

    assert asyncio.run(exercise()) == (200 if configured else 404)


def test_binding_list_pages_through_declared_names(app_database: Engine) -> None:
    admin, _ = _setup(app_database, _with_webhooks(60))
    headers = {
        "Authorization": f"Bearer {issue_access(SESSIONS, admin, uuid4(), at=NOW)}"
    }

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=_transport(app_database),
            base_url="https://example.org/api/v1/",
            headers={**HEADERS, **headers},
        ) as client:
            first = (await client.get("webhook-bindings")).json()
            assert len(first["items"]) == 50
            assert first["next_cursor"] == f"Draft/{first['items'][-1]['name']}"

            names: list[str] = []
            cursor = None
            pages = 0
            while True:
                params = {"limit": 25} | ({"cursor": cursor} if cursor else {})
                page = (await client.get("webhook-bindings", params=params)).json()
                assert len(page["items"]) <= 25
                names += [item["name"] for item in page["items"]]
                pages += 1
                cursor = page["next_cursor"]
                if cursor is None:
                    break
            assert pages == 3
            assert names == [f"hook-{n:02d}" for n in range(60)]

            one = (await client.get("webhook-bindings", params={"limit": 1})).json()
            assert len(one["items"]) == 1 and one["next_cursor"] is not None
            everything = await client.get("webhook-bindings", params={"limit": 200})
            assert everything.status_code == 200
            assert len(everything.json()["items"]) == 60
            assert everything.json()["next_cursor"] is None
            for query in ({"limit": 0}, {"limit": 201}, {"cursor": "no-separator"}):
                refused = await client.get("webhook-bindings", params=query)
                assert refused.status_code == 422

    asyncio.run(exercise())


@pytest.mark.story("US-NTF-05")
@pytest.mark.story("US-DES-07")
def test_bindings_are_administrator_only_and_secrets_show_once(
    app_database: Engine,
) -> None:
    admin, member = _setup(app_database)
    admin_auth = {
        "Authorization": f"Bearer {issue_access(SESSIONS, admin, uuid4(), at=NOW)}"
    }
    member_auth = {
        "Authorization": f"Bearer {issue_access(SESSIONS, member, uuid4(), at=NOW)}"
    }
    old = "https://example.org/hooks/finance"
    new = "https://example.org/hooks/finance-v2"

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=_transport(app_database),
            base_url="https://example.org/api/v1/",
            headers={**HEADERS, **admin_auth},
        ) as client:
            listed = await client.get("webhook-bindings")
            assert listed.json() == {
                "items": [
                    {
                        "process": "Draft",
                        "name": "finance",
                        "events": ["RunStarted"],
                        "status": "unbound",
                        "url": None,
                    }
                ],
                "next_cursor": None,
            }
            assert listed.headers["cache-control"] == "no-store"
            path = "webhook-bindings/Draft/finance"
            outsider = member_auth
            assert (
                await client.get("webhook-bindings", headers=outsider)
            ).status_code == 403
            assert (
                await client.put(path, json={"url": old}, headers=outsider)
            ).status_code == 403
            assert (await client.delete(path, headers=outsider)).status_code == 403

            created = await client.put(path, json={"url": old})
            assert created.status_code == 201
            assert created.headers["cache-control"] == "no-store"
            body = created.json()
            assert body["status"] == "bound" and body["secret"].startswith("whsec_")
            with Session(app_database) as db:
                row = db.get(WebhookBinding, ("Draft", "finance"))
                assert row is not None and row.url == old
                assert body["secret"].encode() not in row.secret_ciphertext
                assert (
                    open_secret(
                        KEYS, "Draft", "finance", row.key_id, row.secret_ciphertext
                    )
                    == body["secret"]
                )

            rebound = await client.put(path, json={"url": new})
            assert rebound.status_code == 200
            assert rebound.json()["secret"] is None and rebound.json()["url"] == new
            with Session(app_database) as db:
                assert db.exec(select(func.count()).select_from(Definition)).one() == 1
                assert db.get(
                    WebhookBinding, ("Draft", "finance")
                ).secret_ciphertext == (row.secret_ciphertext)

            assert (
                await client.put("webhook-bindings/Draft/audit", json={"url": old})
            ).status_code == 404
            assert (
                await client.put("webhook-bindings/Other/finance", json={"url": old})
            ).status_code == 404
            for unsafe in [
                "http://example.org/hook",
                "https://user:pass@example.org/hook",
                "https://example.org/hook#part",
                "https://example.org/hook with space",
            ]:
                refused = await client.put(path, json={"url": unsafe})
                assert refused.status_code == 422
                assert refused.json()["type"] == problem_type("invalid_request")
            private = await client.put(
                path, json={"url": "https://internal.example.org/hook"}
            )
            assert private.status_code == 422
            assert private.json()["type"] == problem_type("webhook_target_refused")

            listed = await client.get("webhook-bindings")
            assert listed.json()["items"][0]["url"] == new
            assert "secret" not in listed.text
            assert (await client.delete(path)).status_code == 204
            assert (await client.delete(path)).status_code == 404
            assert (await client.get("webhook-bindings")).json()["items"][0][
                "status"
            ] == ("unbound")

    asyncio.run(exercise())
    with Session(app_database) as db:
        assert db.get(WebhookBinding, ("Draft", "finance")) is None


def test_refused_binding_writes_nothing(app_database: Engine) -> None:
    admin, _ = _setup(app_database)
    admin_auth = {
        "Authorization": f"Bearer {issue_access(SESSIONS, admin, uuid4(), at=NOW)}"
    }

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=_transport(app_database),
            base_url="https://example.org/api/v1/",
            headers={**HEADERS, **admin_auth},
        ) as client:
            refused = await client.put(
                "webhook-bindings/Draft/finance",
                json={"url": "https://internal.example.org/hook"},
            )
            assert refused.status_code == 422

    asyncio.run(exercise())
    with Session(app_database) as db:
        assert db.get(WebhookBinding, ("Draft", "finance")) is None
