"""Page through open tasks by keyset, for oversight and for the worklist (ADR-0097)."""

import asyncio
from functools import partial

import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.db.identity import Group, GroupMembership, Source, User

from .test_cancellation import _call, _seed


@pytest.mark.story("US-RUN-16")
def test_open_tasks_of_a_run_page_through_every_assignee(app_database: Engine) -> None:
    users = _seed(app_database)
    crowd = [User(display_name=f"member {n}") for n in range(60)]
    with Session(app_database, expire_on_commit=False) as db, db.begin():
        finance = db.exec(select(Group).where(Group.name == "Finance")).one()
        db.add_all(crowd)
        db.flush()
        db.add_all(
            GroupMembership(user_id=user.id, group_id=finance.id, source=Source.local)
            for user in crowd
        )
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
        path = f"runs/{run['id']}/tasks"

        # The sign-off step waits on mary, ben, ops and the 60 new members.
        first = await request("ops", "get", path, 200)
        assert len(first["items"]) == 50
        assert first["next_cursor"] == first["items"][-1]["id"]

        seen: list[str] = []
        cursor = None
        pages = 0
        while True:
            query = f"?limit=25&cursor={cursor}" if cursor else "?limit=25"
            page = await request("ops", "get", path + query, 200)
            assert len(page["items"]) <= 25
            seen += [item["id"] for item in page["items"]]
            pages += 1
            cursor = page["next_cursor"]
            if cursor is None:
                break
        assert pages == 3
        assert len(seen) == len(set(seen)) == 63

        everything = await request("ops", "get", path + "?limit=200", 200)
        assert len(everything["items"]) == 63
        assert everything["next_cursor"] is None
        one = await request("ops", "get", path + "?limit=1", 200)
        assert len(one["items"]) == 1 and one["next_cursor"] is not None
        await request("ops", "get", path + "?limit=0", 422)
        await request("ops", "get", path + "?limit=201", 422)
        await request("ops", "get", f"{path}?cursor=not-a-uuid", 422)

    asyncio.run(exercise())


@pytest.mark.story("US-RUN-16")
def test_open_tasks_page_past_a_cursor_that_was_submitted(
    app_database: Engine,
) -> None:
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
        path = f"runs/{run['id']}/tasks"
        listed = await request("ops", "get", path + "?limit=200", 200)
        open_ids = [item["id"] for item in listed["items"]]
        # The draft is closed, so it is not in the list. Its ID still marks a position.
        after = await request(
            "ops", "get", f"{path}?limit=200&cursor={draft['id']}", 200
        )
        assert [item["id"] for item in after["items"]] == [
            task_id for task_id in open_ids if task_id > draft["id"]
        ]
        assert after["next_cursor"] is None

    asyncio.run(exercise())


def test_my_tasks_page_past_a_cursor_that_was_submitted(app_database: Engine) -> None:
    users = _seed(app_database)
    request = partial(_call, app_database, users)

    async def exercise() -> None:
        definition = await request("jane", "upload", "definitions", 200)
        for _ in range(3):
            await request(
                "jane", "post", "runs", 200, body={"definition_id": definition["id"]}
            )
        listed = await request("jane", "get", "tasks?limit=200", 200)
        ids = [item["id"] for item in listed["items"]]
        assert len(ids) == 3
        (first,) = (await request("jane", "get", "tasks?limit=1", 200))["items"]
        assert first["id"] == ids[0]
        # Submitting the first task between two pages closes it in its own run only.
        await request(
            "jane",
            "post",
            f"tasks/{first['id']}/submissions",
            200,
            body={"head_seq": first["head_seq"], "data": {"summary": "Done"}},
        )
        page = await request("jane", "get", f"tasks?limit=1&cursor={first['id']}", 200)
        assert [item["id"] for item in page["items"]] == ids[1:2]
        assert page["next_cursor"] == ids[1]
        rest = await request(
            "jane", "get", f"tasks?limit=200&cursor={first['id']}", 200
        )
        assert [item["id"] for item in rest["items"]] == ids[1:]
        assert rest["next_cursor"] is None
        await request("jane", "get", "tasks?cursor=not-a-uuid", 422)

    asyncio.run(exercise())
