"""Designers and administrators manage shared webhooks over the API (ADR-0112)."""

import asyncio
import json
from collections.abc import Callable, Coroutine
from datetime import timedelta
from io import BytesIO
from typing import Any
from uuid import UUID, uuid4
from zipfile import ZipFile

import httpx2
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from prozesswerk.api import create_app
from prozesswerk.api.problems import problem_type
from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.auth.tokens import issue_access
from prozesswerk.config.auth import AuthConfig, LoginLimits
from prozesswerk.db.audit import SystemEvent
from prozesswerk.db.identity import Group, GroupMembership, Source, User
from prozesswerk.db.notifications import Webhook, WebhookValue
from prozesswerk.db.runs import Run
from prozesswerk.notifications.registry import open_value
from prozesswerk.processes.deployment import deploy
from tests.integration.test_api import CREDS, HEADERS, NOW, SESSIONS

from .test_provider_credentials import KEYS

AUTH = AuthConfig(
    local_enabled=True,
    limits=LoginLimits(per_username=3, per_ip=5, window=timedelta(minutes=1)),
)
_ANSWERS = {
    "example.org": ["93.184.216.34"],
    "other.example.org": ["93.184.216.35"],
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


HOOK = "https://example.org/hooks/finance"


def _bundle(document: bytes) -> bytes:
    data = BytesIO()
    with ZipFile(data, "w") as bundle:
        bundle.writestr("process.bpmn", document)
    return data.getvalue()


def _named(name: str, *webhooks: str) -> bytes:
    """Return the draft process under another name, declaring other webhooks."""
    hooks = "".join(
        f'<pw:webhook name="{hook}" events="RunStarted"/>' for hook in webhooks
    )
    return _DRAFT.replace(b'name="Draft"', f'name="{name}"'.encode()).replace(
        b'<pw:webhook name="finance" events="RunStarted"/>', hooks.encode()
    )


def _resolve(host: str) -> list[str]:
    return _ANSWERS[host]


def _setup(engine: Engine, *documents: bytes) -> dict[str, UUID]:
    """Deploy the processes, and return an administrator, a designer and a member."""
    with Session(engine) as db, db.begin():
        users = {"admin": bootstrap(db, "jane", CREDS["password"], at=NOW)}
        designers = Group(name="Designers")
        db.add(designers)
        db.flush()
        for role in ("designer", "member"):
            user = User(display_name=role)
            db.add(user)
            db.flush()
            users[role] = user.id
        db.add(
            GroupMembership(
                group_id=designers.id, user_id=users["designer"], source=Source.local
            )
        )
        for document in documents or (_DRAFT,):
            deploy(
                db,
                users["admin"],
                _bundle(document),
                uuid4(),
                NOW,
                timedelta(hours=1),
            )
        return users


Exercise = Callable[[httpx2.AsyncClient], Coroutine[Any, Any, None]]


def _call(engine: Engine, user: UUID, exercise: Exercise, configured: bool = True):
    """Run requests as one user, with or without the secrets ring."""
    app = create_app(
        engine,
        AUTH,
        SESSIONS,
        clock=lambda: NOW,
        secrets=KEYS if configured else None,
        resolver=_resolve,
    )
    token = issue_access(SESSIONS, user, uuid4(), at=NOW)

    async def run() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="https://example.org/api/v1/",
            headers={**HEADERS, "Authorization": f"Bearer {token}"},
        ) as client:
            await exercise(client)

    asyncio.run(run())


async def _create(
    client: httpx2.AsyncClient, name: str = "finance", **settings: object
) -> dict[str, Any]:
    response = await client.put(
        f"webhooks/{name}", params={"create": True}, json={"url": HOOK, **settings}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _stored(engine: Engine) -> dict[tuple[str, str], str]:
    """Return the opened values of every webhook, except signing secrets."""
    with Session(engine) as db:
        rows = db.exec(select(WebhookValue).where(WebhookValue.kind != "signing"))
        return {(row.kind, row.name): open_value(KEYS, row) for row in rows}


def _audit(engine: Engine) -> list[tuple[str, str, dict[str, object]]]:
    with Session(engine) as db:
        rows = db.exec(
            select(SystemEvent).where(col(SystemEvent.type).startswith("Webhook"))
        ).all()
        return [(row.type.value, row.actor, row.payload) for row in rows]


@pytest.mark.parametrize("configured", [False, True])
def test_routes_need_the_secrets_ring_only(
    app_database: Engine, configured: bool
) -> None:
    users = _setup(app_database)

    async def exercise(client: httpx2.AsyncClient) -> None:
        for path in ("webhooks", "webhook-declarations"):
            status = (await client.get(path)).status_code
            assert status == (200 if configured else 404)

    _call(app_database, users["admin"], exercise, configured)


@pytest.mark.story("US-NTF-07")
@pytest.mark.parametrize("role", ["admin", "designer"])
def test_editors_manage_webhooks_and_the_secret_shows_once(
    app_database: Engine, role: str
) -> None:
    users = _setup(app_database)

    async def exercise(client: httpx2.AsyncClient) -> None:
        created = await client.put(
            "webhooks/finance",
            params={"create": True},
            json={"url": HOOK, "description": "Ledger"},
        )
        assert created.status_code == 201
        assert created.headers["cache-control"] == "no-store"
        view = created.json()
        secret = view.pop("secret")
        assert secret.startswith("whsec_")
        assert view == {
            "name": "finance",
            "description": "Ledger",
            "url": HOOK,
            "process": None,
            "bearer": None,
            "headers": [],
            "query": [],
            "used_by": ["Draft"],
        }
        with Session(app_database) as db:
            row = db.get_one(WebhookValue, ("finance", "signing", ""))
            assert row.ciphertext is not None
            assert secret.encode() not in row.ciphertext
            assert open_value(KEYS, row) == secret
        assert (await client.get("webhooks/finance")).json() == view
        assert (await client.get("webhooks")).json() == {
            "items": [view],
            "next_cursor": None,
        }
        changed = await client.put(
            "webhooks/finance", json={"url": HOOK, "description": "Books"}
        )
        assert changed.status_code == 200
        assert changed.json()["secret"] is None
        assert changed.json()["description"] == "Books"
        assert (await client.delete("webhooks/finance")).status_code == 204
        assert (await client.get("webhooks/finance")).status_code == 404

    _call(app_database, users[role], exercise)
    with Session(app_database) as db:
        assert db.exec(select(Webhook)).all() == []
        assert db.exec(select(WebhookValue)).all() == []


def test_members_cannot_read_or_change_webhooks(app_database: Engine) -> None:
    users = _setup(app_database)

    async def exercise(client: httpx2.AsyncClient) -> None:
        requests = [
            await client.get("webhooks"),
            await client.get("webhooks/finance"),
            await client.get("webhook-declarations"),
            await client.put("webhooks/finance", json={"url": HOOK}),
            await client.put(
                "webhooks/finance", params={"create": True}, json={"url": HOOK}
            ),
            await client.delete("webhooks/finance"),
        ]
        assert [response.status_code for response in requests] == [403] * 6

    _call(app_database, users["member"], exercise)


def test_create_and_change_do_not_replace_each_other(app_database: Engine) -> None:
    users = _setup(app_database)

    async def exercise(client: httpx2.AsyncClient) -> None:
        missing = await client.put("webhooks/finance", json={"url": HOOK})
        assert missing.status_code == 404
        assert (await client.delete("webhooks/finance")).status_code == 404
        await _create(client)
        again = await client.put(
            "webhooks/finance", params={"create": True}, json={"url": HOOK}
        )
        assert again.status_code == 409
        assert again.json()["type"] == problem_type("webhook_exists")

    _call(app_database, users["admin"], exercise)


def test_secret_values_are_sealed_kept_replaced_and_never_returned(
    app_database: Engine,
) -> None:
    users = _setup(app_database)

    async def exercise(client: httpx2.AsyncClient) -> None:
        view = await _create(
            client,
            bearer={"value": "token-1"},
            headers=[
                {"name": "X-Team", "value": "books"},
                {"name": "X-Key", "value": "key-1", "secret": True},
            ],
            query=[{"name": "code", "value": "code-1", "secret": True}],
        )
        del view["secret"]
        assert view["bearer"] == {"value": None}
        assert view["headers"] == [
            {"name": "x-key", "value": None, "secret": True},
            {"name": "x-team", "value": "books", "secret": False},
        ]
        assert view["query"] == [{"name": "code", "value": None, "secret": True}]
        listed = (await client.get("webhooks")).text
        for secret in ("token-1", "key-1", "code-1"):
            assert secret not in listed
        with Session(app_database) as db:
            dump = str(db.execute(text("SELECT * FROM webhook_value")).all())
            assert "token-1" not in dump and "key-1" not in dump

        # Sending back what was read changes nothing.
        settings = {k: v for k, v in view.items() if k not in ("name", "used_by")}
        same = await client.put("webhooks/finance", json=settings)
        assert same.status_code == 200
        assert _stored(app_database) == {
            ("bearer", ""): "token-1",
            ("header", "x-key"): "key-1",
            ("header", "x-team"): "books",
            ("query", "code"): "code-1",
        }
        assert [event for event, _, _ in _audit(app_database)] == ["WebhookCreated"]

        settings["bearer"] = {"value": "token-2"}
        settings["headers"] = [
            {"name": "x-key", "value": "now-plain"},
            {"name": "x-team", "value": "hidden", "secret": True},
        ]
        settings["query"] = []
        assert (await client.put("webhooks/finance", json=settings)).status_code == 200
        assert _stored(app_database) == {
            ("bearer", ""): "token-2",
            ("header", "x-key"): "now-plain",
            ("header", "x-team"): "hidden",
        }
        await client.put("webhooks/finance", json={"url": HOOK})
        assert _stored(app_database) == {}

    _call(app_database, users["admin"], exercise)


@pytest.mark.story("US-NTF-07")
@pytest.mark.parametrize(
    ("url", "kept"),
    [
        ("https://example.org:443/other", True),
        ("https://EXAMPLE.org/other?x=1", True),
        ("https://example.org:8443/hooks/finance", False),
        ("https://other.example.org/hooks/finance", False),
    ],
)
def test_t18_secrets_do_not_follow_a_webhook_to_another_origin(
    app_database: Engine, url: str, kept: bool
) -> None:
    users = _setup(app_database)

    async def exercise(client: httpx2.AsyncClient) -> None:
        secrets: dict[str, object] = {
            "bearer": {"value": None},
            "headers": [{"name": "x-key", "secret": True}],
        }
        await _create(
            client,
            bearer={"value": "token"},
            headers=[{"name": "x-key", "value": "key", "secret": True}],
        )
        moved = await client.put("webhooks/finance", json={"url": url, **secrets})
        assert moved.status_code == (200 if kept else 422)
        if kept:
            return
        assert moved.json()["type"] == problem_type("webhook_secret_required")
        assert (await client.get("webhooks/finance")).json()["url"] == HOOK
        # The move works once the secrets are set again, or left out.
        again = await client.put(
            "webhooks/finance", json={"url": url, "bearer": {"value": "new"}}
        )
        assert again.status_code == 200
        assert _stored(app_database) == {("bearer", ""): "new"}

    _call(app_database, users["designer"], exercise)


@pytest.mark.parametrize(
    ("settings", "field"),
    [
        ({"bearer": {}}, "bearer"),
        ({"headers": [{"name": "x-new", "secret": True}]}, "x-new"),
        ({"headers": [{"name": "x-plain", "secret": True}]}, "x-plain"),
    ],
)
def test_a_secret_that_is_not_stored_cannot_be_kept(
    app_database: Engine, settings: dict[str, object], field: str
) -> None:
    users = _setup(app_database)

    async def exercise(client: httpx2.AsyncClient) -> None:
        await _create(client, headers=[{"name": "x-plain", "value": "1"}])
        refused = await client.put("webhooks/finance", json={"url": HOOK, **settings})
        assert refused.status_code == 422
        assert refused.json()["type"] == problem_type("webhook_secret_required")
        assert refused.json()["field"] == field

    _call(app_database, users["admin"], exercise)


@pytest.mark.parametrize(
    "settings",
    [
        {"url": "http://example.org/hook"},
        {"url": "https://user:pass@example.org/hook"},
        {"url": "https://example.org/hook#part"},
        {"url": "https://example.org/hook with space"},
        {"url": "https://example.org:99999/hook"},
        {"url": "https:///hook"},
        {"bearer": {"value": ""}},
        {"bearer": {"value": "two words"}},
        {"headers": [{"name": "x-plain"}]},
        {"headers": [{"name": "x a", "value": "1"}]},
        {"headers": [{"name": "x-a", "value": "1\r\nx-b: 2"}]},
        {"headers": [{"name": "x-a", "value": " padded"}]},
        {"headers": [{"name": "x-a", "value": "ü"}]},
        {"headers": [{"name": "Authorization", "value": "Basic x"}]},
        {"headers": [{"name": "Host", "value": "internal"}]},
        {"headers": [{"name": "Content-Length", "value": "0"}]},
        {"headers": [{"name": "Webhook-Signature", "value": "v1,x"}]},
        {"headers": [{"name": "X-A", "value": "1"}, {"name": "x-a", "value": "2"}]},
        {"query": [{"name": "a", "value": "1"}, {"name": "a", "value": "2"}]},
        {"query": [{"name": "a", "value": "x\u0000"}]},
        {"query": [{"name": f"a{n}", "value": "1"} for n in range(21)]},
        {"events": ["RunStarted"]},
    ],
)
def test_invalid_settings_are_refused_without_an_echo(
    app_database: Engine, settings: dict[str, object]
) -> None:
    users = _setup(app_database)

    async def exercise(client: httpx2.AsyncClient) -> None:
        refused = await client.put(
            "webhooks/finance", params={"create": True}, json={"url": HOOK} | settings
        )
        assert refused.status_code == 422
        assert refused.json()["type"] == problem_type("invalid_request")
        assert "two words" not in refused.text

    _call(app_database, users["admin"], exercise)
    with Session(app_database) as db:
        assert db.exec(select(Webhook)).all() == []


@pytest.mark.story("US-NTF-03")
def test_private_target_and_unknown_process_are_refused(app_database: Engine) -> None:
    users = _setup(app_database)

    async def exercise(client: httpx2.AsyncClient) -> None:
        for settings, problem in [
            ({"url": "https://internal.example.org/x"}, "webhook_target_refused"),
            ({"url": HOOK, "process": "Missing"}, "webhook_process_unknown"),
        ]:
            refused = await client.put(
                "webhooks/finance", params={"create": True}, json=settings
            )
            assert refused.status_code == 422
            assert refused.json()["type"] == problem_type(problem)
        bad = await client.put(
            "webhooks/Finance", params={"create": True}, json={"url": HOOK}
        )
        assert bad.status_code == 422

    _call(app_database, users["admin"], exercise)
    with Session(app_database) as db:
        assert db.exec(select(Webhook)).all() == []


@pytest.mark.story("US-NTF-07")
def test_changes_are_audited_without_secrets_or_full_urls(
    app_database: Engine,
) -> None:
    users = _setup(app_database)
    moved = "https://other.example.org:8443/token-in-path"

    async def exercise(client: httpx2.AsyncClient) -> None:
        await _create(client, bearer={"value": "token-1"})
        await client.put(
            "webhooks/finance",
            json={
                "url": moved,
                "process": "Draft",
                "headers": [{"name": "x-a", "value": "plain-value"}],
            },
        )
        await client.delete("webhooks/finance")

    _call(app_database, users["designer"], exercise)
    events = _audit(app_database)
    assert {actor for _, actor, _ in events} == {str(users["designer"])}
    # The events share one timestamp, so compare them by type.
    assert {event: payload for event, _, payload in events} == {
        "WebhookCreated": {"name": "finance", "host": "example.org", "process": None},
        "WebhookChanged": {
            "name": "finance",
            "host": "other.example.org:8443",
            "process": "Draft",
            "old_host": "example.org",
            "old_process": None,
            "fields": ["bearer", "headers", "process", "url"],
        },
        "WebhookDeleted": {
            "name": "finance",
            "host": "other.example.org:8443",
            "process": "Draft",
        },
    }
    dump = json.dumps([payload for _, _, payload in events])
    assert "token" not in dump and "plain-value" not in dump


@pytest.mark.story("US-NTF-05")
@pytest.mark.story("US-DES-07")
def test_declarations_show_which_names_have_a_usable_webhook(
    app_database: Engine,
) -> None:
    users = _setup(
        app_database, _named("A/B", "finance", "local"), _named("Draft", "local")
    )

    async def exercise(client: httpx2.AsyncClient) -> None:
        await _create(client, "local", process="Draft")
        everything = (await client.get("webhook-declarations")).json()
        assert everything == {
            "items": [
                {
                    "process": process,
                    "name": name,
                    "events": ["RunStarted"],
                    "status": status,
                }
                for process, name, status in [
                    ("A/B", "finance", "unbound"),
                    ("A/B", "local", "unbound"),
                    ("Draft", "local", "bound"),
                ]
            ],
            "next_cursor": None,
        }
        items: list[object] = []
        params: dict[str, object] = {"limit": 1}
        for _ in range(3):
            page = (await client.get("webhook-declarations", params=params)).json()
            items += page["items"]
            params["cursor"] = page["next_cursor"]
        assert items == everything["items"] and params["cursor"] is None
        for query in ({"limit": 0}, {"limit": 201}, {"cursor": "no-separator"}):
            refused = await client.get("webhook-declarations", params=query)
            assert refused.status_code == 422

    _call(app_database, users["admin"], exercise)


def test_webhook_list_pages_by_name(app_database: Engine) -> None:
    users = _setup(app_database)

    async def exercise(client: httpx2.AsyncClient) -> None:
        for name in ("c", "a", "b"):
            await _create(client, name)
        first = (await client.get("webhooks", params={"limit": 2})).json()
        assert [item["name"] for item in first["items"]] == ["a", "b"]
        assert first["next_cursor"] == "b"
        rest = await client.get("webhooks", params={"cursor": "b"})
        assert [item["name"] for item in rest.json()["items"]] == ["c"]
        assert rest.json()["next_cursor"] is None

    _call(app_database, users["admin"], exercise)


def test_used_by_includes_older_versions_only_while_they_run(
    app_database: Engine,
) -> None:
    users = _setup(app_database)
    with Session(app_database) as db, db.begin():
        first = db.execute(text("SELECT id FROM definition")).scalar_one()
        db.add(
            Run(
                definition_id=first,
                starter_id=users["admin"],
                status="running",
                head_seq=0,
                started_at=NOW,
            )
        )
        deploy(
            db,
            users["admin"],
            _bundle(_named("Draft", "other")),
            uuid4(),
            NOW,
            timedelta(hours=1),
        )

    async def exercise(client: httpx2.AsyncClient) -> None:
        assert (await _create(client))["used_by"] == ["Draft"]
        with Session(app_database) as db, db.begin():
            db.execute(
                text("UPDATE run SET status = 'completed', completed_at = now()")
            )
        assert (await client.get("webhooks/finance")).json()["used_by"] == []

    _call(app_database, users["admin"], exercise)


def test_deployment_names_the_webhooks_it_cannot_use(app_database: Engine) -> None:
    users = _setup(app_database)

    async def exercise(client: httpx2.AsyncClient) -> None:
        await _create(client)
        await _create(client, "theirs", process="Draft")
        response = await client.post(
            "definitions",
            content=_bundle(_named("Second", "finance", "theirs", "missing")),
            headers={
                "Content-Type": "application/zip",
                "Idempotency-Key": str(uuid4()),
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["unbound_webhooks"] == ["theirs", "missing"]

    _call(app_database, users["designer"], exercise)


@pytest.mark.parametrize(
    "values",
    [
        "'bearer', '', 'plain', NULL, NULL",
        "'header', 'x', NULL, NULL, NULL",
        "'header', 'x', 'plain', 'x', 'k'",
        "'signing', 'x', NULL, 'x', 'k'",
        "'other', 'x', 'plain', NULL, NULL",
    ],
)
def test_database_refuses_values_that_are_not_plain_or_sealed(
    session: Session, values: str
) -> None:
    session.add(Webhook(name="finance", description="", url=HOOK, updated_at=NOW))
    session.flush()
    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(
            text(
                "INSERT INTO webhook_value (webhook_name, kind, name, value, "
                f"ciphertext, key_id) VALUES ('finance', {values})"
            )
        )
