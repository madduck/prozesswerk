"""Let an administrator cancel and archive checklist runs (ADR-0087)."""

import asyncio
from functools import partial
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZipFile

import httpx2
import pytest
from sqlalchemy import Engine
from sqlmodel import Session, col, select

from prozesswerk.api import create_app
from prozesswerk.api.problems import problem_type
from prozesswerk.auth.tokens import issue_access
from prozesswerk.db.identity import Group, GroupMembership, Identity, Source, User
from prozesswerk.db.runs import Activation, Event, Run, Task

from .test_api import AUTH, HEADERS, NOW, SESSIONS

BUNDLE = Path("examples/team-signoff/bundle")


def _archive() -> bytes:
    """Return the example bundle as a ZIP, unchanged."""
    archive = BytesIO()
    with ZipFile(archive, "w") as bundle:
        for path in BUNDLE.rglob("*"):
            if path.is_file():
                bundle.writestr(path.relative_to(BUNDLE).as_posix(), path.read_bytes())
    return archive.getvalue()


def _seed(app_database: Engine) -> dict[str, User]:
    """Create the example's people: a designer, a finance team and an administrator."""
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
    return users


async def _call(
    app_database: Engine,
    users: dict[str, User],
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


@pytest.mark.story("US-RUN-17")
def test_administrator_cancels_a_run_with_a_reason(app_database: Engine) -> None:
    users = _seed(app_database)
    request = partial(_call, app_database, users)

    async def exercise() -> UUID:
        definition = await request("jane", "upload", "definitions", 200)
        run = await request(
            "jane", "post", "runs", 200, body={"definition_id": definition["id"]}
        )
        (draft,) = (await request("jane", "get", "tasks", 200))["items"]
        await request(
            "jane",
            "post",
            f"tasks/{draft['id']}/submissions",
            200,
            body={"head_seq": draft["head_seq"], "data": {"summary": "Draft"}},
        )
        # The sign-off step now waits on mary, ben and ops.
        mary_task = (await request("mary", "get", "tasks", 200))["items"][0]
        url = f"runs/{run['id']}/cancel"
        reason: dict[str, object] = {"reason": "Superseded by version 2"}

        # Only administrators cancel, and an unknown run is not found.
        await request("mary", "post", url, 403, body=reason)
        await request("ops", "post", f"runs/{uuid4()}/cancel", 404, body=reason)
        await request("ops", "post", url, 422, body={"reason": " "})

        key = uuid4()
        cancelled = await request("ops", "post", url, 200, body=reason, key=key)
        assert cancelled["status"] == "cancelled"
        assert cancelled["completed_at"] is None
        assert cancelled["active_steps"] == []
        # A retry with the same key returns the first response.
        assert await request("ops", "post", url, 200, body=reason, key=key) == (
            cancelled
        )
        await request("ops", "post", url, 409, body={"reason": "Other"}, key=key)
        # A second cancellation is refused, with a clear problem type.
        refused = await request("ops", "post", url, 409, body=reason)
        assert refused["type"] == problem_type("run_not_running")

        # Nothing waits any more, and nobody can submit to the run.
        assert (await request("mary", "get", "tasks", 200))["items"] == []
        assert (await request("ops", "get", f"runs/{run['id']}/tasks", 200))[
            "items"
        ] == []
        shown = await request("mary", "get", f"tasks/{mary_task['id']}", 200)
        assert shown["status"] == "cancelled"
        late = await request(
            "mary",
            "post",
            f"tasks/{mary_task['id']}/submissions",
            409,
            body={"head_seq": mary_task["head_seq"]},
        )
        assert late["type"] == problem_type("run_not_running")
        report = await request("ops", "get", f"runs/{run['id']}/replay", 200)
        assert report["mismatches"] == []
        return UUID(run["id"])

    run_id = asyncio.run(exercise())
    with Session(app_database) as db:
        assert db.get_one(Run, run_id).status == "cancelled"
        (event,) = db.exec(
            select(Event).where(Event.run_id == run_id, Event.type == "RunCancelled")
        ).all()
        assert event.actor_id == users["ops"].id
        assert event.payload["reason"] == "Superseded by version 2"
        cancelled = db.exec(
            select(Task)
            .join(Activation, col(Activation.id) == col(Task.activation_id))
            .where(Activation.run_id == run_id, col(Task.status) == "cancelled")
        ).all()
        assert len(cancelled) == 3
        assert {task.closed_seq for task in cancelled} == {event.seq}


@pytest.mark.story("US-RUN-18")
def test_administrator_archives_a_cancelled_run(app_database: Engine) -> None:
    users = _seed(app_database)
    request = partial(_call, app_database, users)

    async def exercise() -> UUID:
        definition = await request("jane", "upload", "definitions", 200)
        cancelled = await request(
            "jane", "post", "runs", 200, body={"definition_id": definition["id"]}
        )
        await request(
            "ops",
            "post",
            f"runs/{cancelled['id']}/cancel",
            200,
            body={"reason": "Mistaken start"},
        )
        running = await request(
            "jane", "post", "runs", 200, body={"definition_id": definition["id"]}
        )
        archive = f"runs/{cancelled['id']}/archive"

        # Only administrators archive, and only a run that has ended.
        await request("jane", "post", archive, 403)
        await request("ops", "post", f"runs/{uuid4()}/archive", 404)
        refused = await request("ops", "post", f"runs/{running['id']}/archive", 409)
        assert refused["type"] == problem_type("run_not_cancelled")

        key = uuid4()
        archived = await request("ops", "post", archive, 200, key=key)
        assert archived["status"] == "archived"
        assert await request("ops", "post", archive, 200, key=key) == archived
        again = await request("ops", "post", archive, 409)
        assert again["type"] == problem_type("run_already_archived")

        # The default list hides archived runs, and the filter shows only them.
        listed = (await request("jane", "get", "runs", 200))["items"]
        assert [run["id"] for run in listed] == [running["id"]]
        either = "runs?status=running&status=cancelled"
        assert (await request("jane", "get", either, 200))["items"] == listed
        assert (await request("jane", "get", "runs?status=cancelled", 200))[
            "items"
        ] == []
        await request("jane", "get", "runs?status=archived", 422)
        shown = (await request("ops", "get", "runs?archived=true", 200))["items"]
        assert [run["id"] for run in shown] == [cancelled["id"]]
        report = await request("ops", "get", f"runs/{cancelled['id']}/replay", 200)
        assert report["mismatches"] == []
        return UUID(cancelled["id"])

    archived_id = asyncio.run(exercise())
    with Session(app_database) as db:
        assert db.get_one(Run, archived_id).status == "archived"
        events = db.exec(
            select(Event.type)
            .where(Event.run_id == archived_id)
            .order_by(col(Event.seq))
        ).all()
        assert events[-2:] == ["RunCancelled", "RunArchived"]
