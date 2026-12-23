"""Let the starter name a run and rename it (US-RUN-21, ADR-0102)."""

import asyncio
from functools import partial
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.db.runs import Event

from .test_cancellation import _call, _seed


@pytest.mark.story("US-RUN-21")
def test_starter_names_a_run_and_renames_it(app_database: Engine) -> None:
    users = _seed(app_database)
    request = partial(_call, app_database, users)

    async def exercise() -> tuple[dict, dict]:
        definition = await request("jane", "upload", "definitions", 200)
        plain = await request(
            "jane", "post", "runs", 200, body={"definition_id": definition["id"]}
        )
        named = await request(
            "jane",
            "post",
            "runs",
            200,
            body={"definition_id": definition["id"], "name": "Q1 budget"},
        )
        assert plain["name"] is None
        assert named["name"] == "Q1 budget"
        renamed = await request(
            "jane",
            "post",
            f"runs/{named['id']}/name",
            200,
            body={"name": "Q1 budget, final"},
        )
        assert renamed["name"] == "Q1 budget, final"
        assert renamed["head_seq"] == named["head_seq"] + 1
        shown = await request("jane", "get", f"runs/{named['id']}", 200)
        assert shown["name"] == "Q1 budget, final"
        replay = await request("ops", "get", f"runs/{named['id']}/replay", 200)
        assert replay["mismatches"] == []
        return named, renamed

    named, _ = asyncio.run(exercise())
    with Session(app_database) as db:
        event = db.exec(
            select(Event).where(
                Event.run_id == UUID(named["id"]), Event.type == "RunRenamed"
            )
        ).one()
        assert event.payload["name"] == "Q1 budget, final"
        assert event.actor_id == users["jane"].id


@pytest.mark.story("US-RUN-21")
def test_only_the_starter_renames_and_bad_names_are_refused(
    app_database: Engine,
) -> None:
    users = _seed(app_database)
    request = partial(_call, app_database, users)

    async def exercise() -> None:
        definition = await request("jane", "upload", "definitions", 200)
        run = await request(
            "jane", "post", "runs", 200, body={"definition_id": definition["id"]}
        )
        path = f"runs/{run['id']}/name"
        # The administrator can see the run, but only the starter may rename it.
        await request("ops", "post", path, 403, body={"name": "Mine now"})
        await request("mary", "post", path, 403, body={"name": "Mine now"})
        await request("jane", "post", f"runs/{uuid4()}/name", 404, body={"name": "x"})
        await request("jane", "post", path, 422, body={"name": "   "})
        await request("jane", "post", path, 422, body={"name": "x" * 121})
        await request(
            "jane",
            "post",
            "runs",
            422,
            body={"definition_id": definition["id"], "name": "x" * 121},
        )
        shown = await request("jane", "get", f"runs/{run['id']}", 200)
        assert shown["name"] is None

    asyncio.run(exercise())


@pytest.mark.story("US-RUN-21")
def test_a_retried_rename_returns_the_first_answer(app_database: Engine) -> None:
    users = _seed(app_database)
    request = partial(_call, app_database, users)
    key = uuid4()

    async def exercise() -> None:
        definition = await request("jane", "upload", "definitions", 200)
        run = await request(
            "jane", "post", "runs", 200, body={"definition_id": definition["id"]}
        )
        path = f"runs/{run['id']}/name"
        first = await request(
            "jane", "post", path, 200, body={"name": "Draft"}, key=key
        )
        again = await request(
            "jane", "post", path, 200, body={"name": "Draft"}, key=key
        )
        assert again == first
        await request("jane", "post", path, 409, body={"name": "Other"}, key=key)
        assert (await request("jane", "get", f"runs/{run['id']}", 200))["head_seq"] == (
            first["head_seq"]
        )

    asyncio.run(exercise())
