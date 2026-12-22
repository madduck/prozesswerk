"""Page through the open tasks of a run for oversight (ADR-0045)."""

import asyncio
from functools import partial
from uuid import uuid4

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
        await request("ops", "get", f"{path}?cursor={uuid4()}", 422)

    asyncio.run(exercise())
