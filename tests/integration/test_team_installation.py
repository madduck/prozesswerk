"""Run the team sign-off example through the public API after bootstrap."""

import asyncio
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import httpx2
import pytest
from sqlalchemy import Engine, create_engine
from sqlmodel import Session

from prozesswerk.api import create_app
from prozesswerk.auth.bootstrap import bootstrap

from .test_api import AUTH, CREDS, HEADERS, NOW, SESSIONS


@pytest.mark.story("US-AUD-01")
@pytest.mark.story("US-AUD-02")
def test_team_installation(app_database: Engine) -> None:
    """Set up a team, finish its first run after a restart and audit it."""
    with Session(app_database) as db, db.begin():
        bootstrap(db, "admin", CREDS["password"], at=NOW)
    reader = create_engine(
        app_database.url.set(username="reader"), hide_parameters=True
    )

    def browser() -> httpx2.AsyncClient:
        app = create_app(
            app_database, AUTH, SESSIONS, clock=lambda: NOW, data_engine=reader
        )
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="https://example.org/api/v1/",
            headers={**HEADERS, "X-Prozesswerk-Session": "cookie"},
        )

    async def exercise() -> None:
        async def login(name: str) -> None:
            http.cookies.clear()
            response = await http.post(
                "auth/local/login", json={**CREDS, "username": name}
            )
            assert response.status_code == 204, response.text

        async def get(path: str) -> dict:
            return (await http.get(path)).raise_for_status().json()

        async def submit(**data: str) -> dict:
            (task,) = (await get("tasks"))["items"]
            response = await http.post(
                f"tasks/{task['id']}/submissions",
                headers={"Idempotency-Key": str(uuid4())},
                json={"head_seq": task["head_seq"], "data": data},
            )
            return response.raise_for_status().json()

        async with browser() as http:
            await login("admin")
            users = {}
            for name in ("jane", "mary", "ben", "joe", "alice", "emily", "auditor"):
                response = await http.post(
                    "users",
                    json={**CREDS, "username": name},
                    headers={"Idempotency-Key": str(uuid4())},
                )
                users[name] = response.raise_for_status().json()["id"]
            for group, members in {
                "Designers": ["jane"],
                "Finance": ["mary", "ben"],
                "Auditors": ["auditor"],
            }.items():
                (
                    await http.post(
                        "groups",
                        json={"name": group},
                        headers={"Idempotency-Key": str(uuid4())},
                    )
                ).raise_for_status()
                for member in members:
                    path = f"users/{users[member]}/local-groups/{group}"
                    (await http.put(path)).raise_for_status()

            await login("jane")
            root = Path("examples/team-signoff/bundle")
            archive = BytesIO()
            with ZipFile(archive, "w") as bundle:
                for path in root.rglob("*"):
                    if path.is_file():
                        bundle.write(path, path.relative_to(root))
            deployed = await http.post(
                "definitions",
                content=archive.getvalue(),
                headers={
                    "Content-Type": "application/zip",
                    "Idempotency-Key": str(uuid4()),
                },
            )
            started = await http.post(
                "runs",
                json={"definition_id": deployed.raise_for_status().json()["id"]},
                headers={"Idempotency-Key": str(uuid4())},
            )
            run = "runs/" + started.raise_for_status().json()["id"]
            values = run + "/deliverables"
            await submit(summary="Confidential draft")

            await login("ben")
            assert len((await get("tasks"))["items"]) == 1
            await login("mary")
            assert (await get(values))["steps"]["draft"] == {
                "summary": "Confidential draft"
            }
            await submit()
            await login("ben")
            assert (await get("tasks"))["items"] == []

            for name in ("joe", "alice"):
                await login(name)
                await submit(
                    result=f"Confidential {name} result",
                    private=f"Confidential {name} notes",
                )

        async with browser() as http:
            await login("emily")
            assert (await get(values))["steps"] == {
                "joe_task": {"result": "Confidential joe result"},
                "alice_task": {"result": "Confidential alice result"},
            }
            finished = await submit(deliverable="Confidential report")
            assert finished["status"] == "completed"
            await login("jane")
            assert (await get(values))["steps"]["finalise"] == {
                "deliverable": "Confidential report"
            }

            await login("admin")
            archived = await http.post(
                run + "/archive", headers={"Idempotency-Key": str(uuid4())}
            )
            assert archived.raise_for_status().json()["status"] == "archived"
            await login("jane")
            assert (await get(values))["steps"]["finalise"] == {
                "deliverable": "Confidential report"
            }

            await login("auditor")
            history = await get(run + "/events")
            assert [event["type"] for event in history["items"][-2:]] == [
                "RunCompleted",
                "RunArchived",
            ]
            replay = await get(run + "/replay")
            assert replay["head_seq"] == finished["head_seq"] + 1
            assert replay["mismatches"] == []
            assert "Confidential" not in str((history, replay))
            # The auditor sees the run with no grant: no records, not 404.
            assert (await http.get(values)).json()["steps"] == {}

    try:
        asyncio.run(exercise())
    finally:
        reader.dispose()
