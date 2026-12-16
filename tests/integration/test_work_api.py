"""Exercise checklist commands across fresh app instances and real commits."""

import asyncio
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZipFile

import httpx2
import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.auth.tokens import issue_access
from prozesswerk.db.identity import Group, GroupMembership, Identity, Source, User
from prozesswerk.db.runs import Activation, Run, Task

from .test_api import HEADERS, NOW, SESSIONS, _transport


@pytest.mark.story("US-AUD-01")
@pytest.mark.story("US-AUD-02")
@pytest.mark.story("US-DES-03")
def test_restart_and_parallel_work(app_database: Engine) -> None:
    names = ["jane", "mary", "ben", "joe", "alice", "emily"]
    users = {name: User(display_name=name) for name in names}
    designers, team = Group(name="Designers"), Group(name="Editors")
    with Session(app_database, expire_on_commit=False) as db, db.begin():
        db.add_all([designers, team, *users.values()])
        db.flush()
        for name, user in users.items():
            db.add(Identity(user_id=user.id, provider="local", subject=name))
        db.add(
            GroupMembership(
                user_id=users["jane"].id, group_id=designers.id, source=Source.local
            )
        )
    root = Path("examples/team-signoff/bundle")
    archive = BytesIO()
    with ZipFile(archive, "w") as bundle:
        for path in root.rglob("*"):
            if path.is_file():
                bundle.writestr(
                    path.relative_to(root).as_posix(),
                    path.read_bytes().replace(b"Finance", b"Editors"),
                )

    async def request(
        name: str,
        path: str,
        status: int | tuple[int, ...] = 200,
        *,
        body: dict[str, object] | None = None,
        key: UUID | None = None,
        upload: bytes | None = None,
    ) -> dict:
        token = issue_access(SESSIONS, users[name].id, uuid4(), at=NOW)
        headers = {
            **HEADERS,
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": str(key or uuid4()),
        }
        async with httpx2.AsyncClient(
            transport=_transport(app_database),
            base_url="https://example.org/api/v1/",
            headers=headers,
        ) as client:
            if upload is not None:
                response = await client.post(
                    path, content=upload, headers={"Content-Type": "application/zip"}
                )
            elif body is not None:
                response = await client.post(path, json=body)
            else:
                response = await client.get(
                    "https://example.org/openapi.json"
                    if path == "/openapi.json"
                    else path
                )
            assert response.status_code in (
                (status,) if isinstance(status, int) else status
            ), response.text
            return response.json()

    async def exercise() -> None:
        spec = await request("jane", "/openapi.json")
        paths = spec["paths"]
        assert (
            "application/zip"
            in paths["/api/v1/definitions"]["post"]["requestBody"]["content"]
        )
        assert (
            paths["/api/v1/tasks/{id}/submissions"]["post"]["requestBody"]["content"][
                "application/json"
            ]["schema"]["$ref"]
            == "#/components/schemas/Submission"
        )
        definition = await request("jane", "definitions", upload=archive.getvalue())
        start = {"definition_id": definition["id"]}
        await request("joe", "runs", 403, body=start)
        await request("jane", "runs", 404, body={"definition_id": str(uuid4())})
        key = uuid4()
        initial = await request("jane", "runs", body=start, key=key)
        run = "runs/" + initial["id"]
        revised = BytesIO(archive.getvalue())
        with ZipFile(revised, "a") as new_version:
            new_version.writestr("assets/revision.txt", "second edition")
        second = await request("jane", "definitions", upload=revised.getvalue())
        assert second["version"] == 2
        await request("jane", "runs", 409, body=start)
        await request("joe", run, 403)
        await request("jane", run + "/replay", 403)
        with Session(app_database) as db, db.begin():
            auditors = Group(name="Auditors")
            db.add(auditors)
            db.flush()
            db.add(
                GroupMembership(
                    group_id=auditors.id, user_id=users["ben"].id, source=Source.local
                )
            )
        await request("ben", f"runs/{uuid4()}/replay", 404)
        await request(
            "jane", "runs", 409, body={"definition_id": str(uuid4())}, key=key
        )
        await request("jane", "tasks?cursor=" + str(uuid4()), 422)
        await request("jane", f"tasks/{uuid4()}/submissions", 404, body={"head_seq": 1})
        (draft,) = (await request("jane", "tasks"))["items"]
        url = f"tasks/{draft['id']}/submissions"
        data = {"head_seq": draft["head_seq"], "data": {"summary": "Private draft"}}
        await request("joe", url, 403, body=data)
        invalid = await request("jane", url, 422, body={"head_seq": draft["head_seq"]})
        assert invalid["fields"] == {"summary": "required"}
        await request("jane", url, 422, body=data)
        assert (await request("jane", run)) == initial
        with Session(app_database) as db, db.begin():
            for name in ["mary", "ben"]:
                db.add(
                    GroupMembership(
                        user_id=users[name].id, group_id=team.id, source=Source.local
                    )
                )
        for invalid_value in ["bad\x00text", [1, {"\x00": False}]]:
            await request(
                "jane",
                url,
                422,
                body={
                    "head_seq": draft["head_seq"],
                    "data": {"summary": invalid_value},
                },
            )
        submit_key = uuid4()
        signed, retry = await asyncio.gather(
            *(request("jane", url, body=data, key=submit_key) for _ in range(2))
        )
        assert signed == retry
        assert signed["active_steps"] == ["signoff"]
        assert await request("jane", "runs", body=start, key=key) == initial
        assert await request("jane", url, body=data, key=submit_key) == signed
        assert (await request("emily", "tasks"))["items"] == []
        attempts = []
        for signer in ["ben", "mary"]:
            (task,) = (await request(signer, "tasks"))["items"]
            attempts.append(
                request(
                    signer,
                    f"tasks/{task['id']}/submissions",
                    (200, 409),
                    body={"head_seq": task["head_seq"]},
                )
            )
        results = await asyncio.gather(*attempts)
        assert {result["status"] for result in results} == {"running", 409}
        assert (await request("jane", run))["active_steps"] == [
            "alice_task",
            "joe_task",
        ]
        for signer in ["ben", "mary"]:
            assert (await request(signer, "tasks"))["items"] == []
        for name, expected in [
            ("alice", ["joe_task"]),
            ("joe", ["finalise"]),
            ("emily", []),
        ]:
            (task,) = (await request(name, "tasks"))["items"]
            target = f"tasks/{task['id']}/submissions"
            payload = {"head_seq": task["head_seq"]}
            if name == "emily":
                payload["data"] = {"deliverable": "Private result"}
            updated = await request(name, target, body=payload)
            assert updated["active_steps"] == expected
            assert (await request("ben", run + "/replay"))["mismatches"] == []
            if name == "alice":
                assert (await request("emily", "tasks"))["items"] == []
        finished = await request("jane", run)
        assert finished["status"] == "completed"
        assert finished["definition_id"] == definition["id"]
        newest = await request("jane", "runs", body={"definition_id": second["id"]})
        assert newest["definition_id"] == second["id"]
        await request("mary", run + "/events", 403)
        history = await request("jane", run + "/events")
        assert await request("ben", run + "/events") == history
        assert "Private" not in str(history)
        with Session(app_database) as db, db.begin():
            stored = db.get_one(Run, UUID(initial["id"]))
            stored.head_seq += 1
            activation = db.exec(
                select(Activation).where(
                    Activation.run_id == stored.id, Activation.step_id == "draft"
                )
            ).one()
            activation.count_total = 0
            task = db.exec(
                select(Task).where(Task.activation_id == activation.id)
            ).one()
            task.closed_seq = 1
        report = await request("ben", run + "/replay")
        assert report["head_seq"] == finished["head_seq"]
        assert report["mismatches"] == ["activations", "run", "tasks"]
        assert await request("ben", run + "/replay") == report
        assert all(event["definition_version"] == 1 for event in history["items"])
        assert history["items"][-1]["type"] == "RunCompleted"
        assert [event["seq"] for event in history["items"]] == list(
            range(1, updated["head_seq"] + 1)
        )

    asyncio.run(exercise())
