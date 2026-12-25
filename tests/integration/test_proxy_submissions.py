"""Let an administrator record a submission for an absent person (ADR-0083)."""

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
from prozesswerk.db.identity import (
    Group,
    GroupMembership,
    Identity,
    Source,
    User,
)
from prozesswerk.db.runs import Event, Task

from .test_api import AUTH, HEADERS, NOW, SESSIONS

BUNDLE = Path("examples/team-signoff/bundle")
SIGNOFF = b'<pw:actor source="participant" ref="finance"/>'


def _archive() -> bytes:
    """Return the example bundle, with the sign-off step allowing proxies."""
    archive = BytesIO()
    with ZipFile(archive, "w") as bundle:
        for path in BUNDLE.rglob("*"):
            if path.is_file():
                content = path.read_bytes()
                if path.name == "process.bpmn":
                    assert content.count(SIGNOFF) == 1
                    content = content.replace(SIGNOFF, SIGNOFF + b"<pw:proxy/>")
                bundle.writestr(path.relative_to(BUNDLE).as_posix(), content)
    return archive.getvalue()


@pytest.mark.story("US-RUN-15")
@pytest.mark.story("US-RUN-16")
def test_administrator_records_a_proxy_submission(app_database: Engine) -> None:
    names = ["jane", "mary", "ben", "joe", "alice", "emily", "ops"]
    users = {name: User(display_name=name) for name in names}
    designers, finance = Group(name="Designers"), Group(name="Finance")
    with Session(app_database, expire_on_commit=False) as db, db.begin():
        admins = db.exec(select(Group).where(Group.name == "Administrators")).one()
        db.add_all([designers, finance, *users.values()])
        db.flush()
        for name, user in users.items():
            db.add(Identity(user_id=user.id, provider="local", subject=name))
        for name, group in (
            ("jane", designers),
            ("mary", finance),
            ("ben", finance),
            ("ops", finance),
            ("ops", admins),
        ):
            db.add(
                GroupMembership(
                    user_id=users[name].id, group_id=group.id, source=Source.local
                )
            )

    async def request(
        name: str,
        method: str,
        path: str,
        status: int,
        *,
        body: dict[str, object] | None = None,
        key: UUID | None = None,
    ) -> dict:
        token = issue_access(SESSIONS, users[name].id, uuid4(), at=NOW)
        headers = {
            **HEADERS,
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": str(key or uuid4()),
        }
        app = create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="https://example.org/api/v1/",
            headers=headers,
        ) as client:
            if method == "upload":
                response = await client.post(
                    path,
                    content=_archive(),
                    headers={"Content-Type": "application/zip"},
                )
            else:
                response = await client.request(method, path, json=body)
            assert response.status_code == status, response.text
            return response.json()

    async def exercise() -> UUID:
        definition = await request("jane", "upload", "definitions", 200)
        run = await request(
            "jane", "post", "runs", 200, body={"definition_id": definition["id"]}
        )
        (draft,) = (await request("jane", "get", "tasks", 200))["items"]
        reason = {"reason": "Away this week"}
        draft_url = f"tasks/{draft['id']}/submissions"
        # The draft step does not declare pw:proxy.
        await request(
            "ops",
            "post",
            draft_url,
            403,
            body={"head_seq": draft["head_seq"], **reason},
        )
        await request(
            "jane",
            "post",
            draft_url,
            200,
            body={"head_seq": draft["head_seq"], "data": {"summary": "Draft"}},
        )
        mary_task = (await request("mary", "get", "tasks", 200))["items"][0]
        ops_task = (await request("ops", "get", "tasks", 200))["items"][0]
        ben_task = (await request("ben", "get", "tasks", 200))["items"][0]
        open_tasks = await request("ops", "get", f"runs/{run['id']}/tasks", 200)
        assigned = sorted(task["actor"]["display_name"] for task in open_tasks["items"])
        assert assigned == ["ben", "mary", "ops"]
        await request("mary", "get", f"runs/{run['id']}/tasks", 404)
        url = f"tasks/{mary_task['id']}/submissions"
        head = mary_task["head_seq"]

        await request("mary", "post", url, 403, body={"head_seq": head, **reason})
        await request("ops", "post", url, 422, body={"head_seq": head, "reason": " "})
        refused = await request(
            "ops",
            "post",
            f"tasks/{ops_task['id']}/submissions",
            409,
            body={"head_seq": head, **reason},
        )
        assert refused["type"] == problem_type("use_own_submission")
        await request(
            "jane",
            "post",
            f"tasks/{ben_task['id']}/submissions",
            403,
            body={"head_seq": head, **reason},
        )

        key = uuid4()
        body = {"head_seq": head, **reason}
        done = await request("ops", "post", url, 200, body=body, key=key)
        assert await request("ops", "post", url, 200, body=body, key=key) == done
        changed = {"head_seq": head, "reason": "Other reason"}
        await request("ops", "post", url, 409, body=changed, key=key)
        await request("ops", "post", url, 409, body=body)
        assert (await request("ben", "get", "tasks", 200))["items"] == []
        replayed = await request("ops", "get", f"runs/{run['id']}/replay", 200)
        assert replayed["mismatches"] == []
        return UUID(run["id"])

    run_id = asyncio.run(exercise())
    with Session(app_database) as db:
        submitted = db.exec(
            select(Event).where(Event.run_id == run_id, Event.type == "TaskSubmitted")
        ).all()
        proxied = [e for e in submitted if e.payload.get("source") == "proxy"]
        assert len(proxied) == 1
        payload = proxied[0].payload
        assert payload["on_behalf_of"] == str(users["mary"].id)
        assert payload["submitted_by"] == str(users["ops"].id)
        assert payload["reason"] == "Away this week"
        task = db.exec(select(Task).where(Task.id == UUID(payload["task_id"]))).one()
        assert task.status == "submitted"
        assert task.actor_id == users["mary"].id
        assert task.submitted_by_id == users["ops"].id
        assert task.source == "proxy"
        assert task.reason == "Away this week"
