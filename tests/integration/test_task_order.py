"""Order open task lists by deadline, then start time, then task ID (ADR-0098)."""

import asyncio
import base64
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any
from uuid import UUID

from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.db.runs import Activation

from .test_cancellation import _call, _seed

DAY = datetime(2026, 1, 1, tzinfo=UTC)
SOON = datetime(2027, 1, 1, tzinfo=UTC)
LATER = datetime(2027, 2, 1, tzinfo=UTC)
Request = Callable[..., Awaitable[Any]]


def _set_step_times(
    app_database: Engine,
    run_id: str,
    step: str,
    activated_at: datetime,
    deadline_at: datetime | None,
) -> None:
    """Set an activation's times directly, since no code writes deadlines yet."""
    with Session(app_database, expire_on_commit=False) as db, db.begin():
        activation = db.exec(
            select(Activation).where(
                Activation.run_id == UUID(run_id), Activation.step_id == step
            )
        ).one()
        activation.activated_at = activated_at
        activation.deadline_at = deadline_at


async def _walk(request: Request, user: str, path: str) -> list[dict[str, Any]]:
    """Read every page of one item at a time and return the items in order."""
    seen: list[dict[str, Any]] = []
    cursor = None
    while True:
        query = "limit=1" + (f"&cursor={cursor}" if cursor else "")
        page = await request(user, "get", f"{path}?{query}", 200)
        seen += page["items"]
        cursor = page["next_cursor"]
        if cursor is None:
            return seen


def test_my_tasks_sort_by_deadline_then_start_then_task_id(
    app_database: Engine,
) -> None:
    users = _seed(app_database)
    request = partial(_call, app_database, users)

    async def exercise() -> None:
        definition = await request("jane", "upload", "definitions", 200)
        runs = []
        for _ in range(4):
            run = await request(
                "jane", "post", "runs", 200, body={"definition_id": definition["id"]}
            )
            runs.append(run["id"])
        # Soonest deadline first, then the rest by start time, earliest first.
        _set_step_times(app_database, runs[0], "draft", DAY + timedelta(days=3), LATER)
        _set_step_times(app_database, runs[1], "draft", DAY + timedelta(days=2), SOON)
        _set_step_times(app_database, runs[2], "draft", DAY + timedelta(days=1), None)
        _set_step_times(app_database, runs[3], "draft", DAY, None)

        listed = await request("jane", "get", "tasks?limit=200", 200)
        assert [item["run_id"] for item in listed["items"]] == [
            runs[1],
            runs[0],
            runs[3],
            runs[2],
        ]
        assert listed["next_cursor"] is None
        assert datetime.fromisoformat(listed["items"][0]["deadline_at"]) == SOON
        assert listed["items"][2]["deadline_at"] is None
        # Paging one task at a time crosses set and unset deadlines.
        assert await _walk(request, "jane", "tasks") == listed["items"]
        await request("jane", "get", "tasks?limit=0", 422)
        await request("jane", "get", "tasks?limit=201", 422)
        await request("jane", "get", "tasks?cursor=not-a-cursor", 422)
        await request("jane", "get", "runs?cursor=not-a-cursor", 422)
        await request("jane", "get", f"tasks?cursor={runs[0]}", 422)

    asyncio.run(exercise())


def test_equal_start_times_sort_by_task_id(app_database: Engine) -> None:
    users = _seed(app_database)
    request = partial(_call, app_database, users)

    async def exercise() -> None:
        definition = await request("jane", "upload", "definitions", 200)
        for _ in range(6):
            run = await request(
                "jane", "post", "runs", 200, body={"definition_id": definition["id"]}
            )
            _set_step_times(app_database, run["id"], "draft", DAY, None)
        listed = await request("jane", "get", "tasks?limit=200", 200)
        ids = [item["id"] for item in listed["items"]]
        assert len(ids) == 6
        assert ids == sorted(ids)

    asyncio.run(exercise())


def test_open_tasks_of_a_run_page_by_deadline(app_database: Engine) -> None:
    users = _seed(app_database)
    request = partial(_call, app_database, users)

    async def exercise() -> None:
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
        _set_step_times(app_database, run["id"], "signoff", DAY, SOON)
        path = f"runs/{run['id']}/tasks"
        full = await request("ops", "get", path + "?limit=200", 200)
        assert len(full["items"]) > 1
        assert all(
            datetime.fromisoformat(item["deadline_at"]) == SOON
            for item in full["items"]
        )
        assert await _walk(request, "ops", path) == full["items"]
        await request("ops", "get", f"{path}?cursor=not-a-cursor", 422)
        invalid = base64.urlsafe_b64encode(b"[]").decode()
        await request("ops", "get", f"{path}?cursor={invalid}", 422)

    asyncio.run(exercise())
