"""Exercise checklist commands across fresh app instances and real commits."""

import asyncio
from datetime import datetime
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZipFile

import httpx2
import pytest
from sqlalchemy import Engine, create_engine
from sqlmodel import Session, select

from prozesswerk.api import create_app
from prozesswerk.api.problems import problem_type
from prozesswerk.auth.tokens import issue_access
from prozesswerk.db.identity import Group, GroupMembership, Identity, Source, User
from prozesswerk.db.runs import Activation, Run, Task

from .test_api import AUTH, HEADERS, NOW, SESSIONS


@pytest.mark.story("US-AUD-01")
@pytest.mark.story("US-AUD-02")
@pytest.mark.story("US-DES-03")
@pytest.mark.story("US-RUN-14")
@pytest.mark.story("US-RUN-24")
@pytest.mark.story("US-DIS-06")
def test_restart_and_parallel_work(app_database: Engine) -> None:
    reader = create_engine(
        app_database.url.set(username="reader"), hide_parameters=True
    )
    names = ["jane", "mary", "ben", "joe", "alice", "emily", "nora"]
    users = {name: User(display_name=name) for name in names}

    def person(name: str) -> dict[str, str]:
        return {"id": str(users[name].id), "display_name": name}

    def steps(view: dict[str, list[dict[str, str]]]) -> list[str]:
        return [step["id"] for step in view["active_steps"]]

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
                    path.read_bytes()
                    .replace(b"Finance", b"Editors")
                    .replace(
                        b'<pw:actor source="participant" ref="joe"/>',
                        b'<pw:actor source="participant" ref="joe"/><pw:deliverable field="result" recipient="alice"/>',
                    ),
                )

    async def request(
        name: str,
        path: str,
        status: int | tuple[int, ...] = 200,
        *,
        body: dict[str, object] | None = None,
        key: UUID | None = None,
        upload: bytes | None = None,
        data_reader: Engine | None = reader,
    ) -> dict:
        token = issue_access(SESSIONS, users[name].id, uuid4(), at=NOW)
        headers = {
            **HEADERS,
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": str(key or uuid4()),
        }
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(
                app=create_app(
                    app_database,
                    AUTH,
                    SESSIONS,
                    clock=lambda: NOW,
                    data_engine=data_reader,
                )
            ),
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
            if path.endswith("/deliverables"):
                assert response.headers["cache-control"] == "no-store"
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
        # Draft is a person step, so no team waits yet.
        assert (await request("jane", "runs?team=Editors"))["items"] == []
        run = "runs/" + initial["id"]
        values = run + "/deliverables"
        await request("ben", values, 404)
        await request("ben", f"runs/{uuid4()}/deliverables", 404)
        # The starter sees the open run, so reads have no records, not a 404.
        assert (await request("jane", values))["steps"] == {}
        revised = BytesIO(archive.getvalue())
        with ZipFile(revised, "a") as new_version:
            new_version.writestr("assets/revision.txt", "second edition")
        second = await request("jane", "definitions", upload=revised.getvalue())
        assert second["version"] == 2
        superseded = await request("jane", "runs", 409, body=start)
        assert superseded["type"] == problem_type("superseded_definition")
        # Joe is declared for his step ahead, so he sees the run; Mary is not.
        await request("joe", run)
        await request("mary", run, 404)
        await request("jane", run + "/replay", 404)
        await request("joe", run + "/replay", 404)
        assert (await request("joe", run + "/deliverables"))["steps"] == {}
        await request("joe", run + "/events", 404)
        for suffix in ("", "/deliverables", "/replay", "/events"):
            hidden = await request("mary", run + suffix, 404)
            missing = await request("joe", f"runs/{uuid4()}{suffix}", 404)
            assert hidden == missing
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
        reused = await request(
            "jane", "runs", 409, body={"definition_id": str(uuid4())}, key=key
        )
        assert reused["type"] == problem_type("idempotency_conflict")
        await request("jane", "tasks?cursor=not-a-uuid", 422)
        await request("jane", f"tasks/{uuid4()}/submissions", 404, body={"head_seq": 1})
        (draft,) = (await request("jane", "tasks"))["items"]
        await request("joe", f"tasks/{draft['id']}", 404)
        await request("jane", f"tasks/{draft['id']}")
        assert (await request("jane", f"tasks?run={initial['id']}"))["items"] == [draft]
        assert (await request("jane", f"tasks?run={uuid4()}"))["items"] == []
        url = f"tasks/{draft['id']}/submissions"
        data = {"head_seq": draft["head_seq"], "data": {"summary": "Private draft"}}
        await request("joe", url, 404, body=data)
        invalid = await request("jane", url, 422, body={"head_seq": draft["head_seq"]})
        assert invalid["fields"] == {"summary": "required"}
        assert invalid["type"] == problem_type("invalid_request")
        stale = {**data, "head_seq": draft["head_seq"] - 1}
        outdated = await request("jane", url, 409, body=stale)
        assert outdated["type"] == problem_type("stale_revision")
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
        again = await request("jane", url, 409, body=data)
        assert again["type"] == problem_type("already_submitted")
        draft_values = {"draft": {"summary": "Private draft"}}
        for actor in ("jane", "mary", "ben"):
            assert await request(actor, values) == {
                "steps": draft_values,
                "names": {"draft": "Draft"},
                "labels": {"draft": {}},
                "links": {"draft": []},
                "head_seq": signed["head_seq"],
            }
        # Emily is declared for the finalise step ahead, so she sees the run.
        assert (await request("emily", values))["steps"] == {}
        await request("jane", values, 503, data_reader=None)
        await request("jane", values, 503, data_reader=app_database)
        assert steps(signed) == ["signoff"]
        queue = await request("ben", "runs?team=Editors")
        assert [run["id"] for run in queue["items"]] == [initial["id"]]
        # Jane started the run, so she sees it in the queue.
        jane_queue = await request("jane", "runs?team=Editors")
        assert [run["id"] for run in jane_queue["items"]] == [initial["id"]]
        # Nora joins the team after the signoff opened. She takes no part in the
        # run, so the queue does not show it to her.
        with Session(app_database) as db, db.begin():
            db.add(
                GroupMembership(
                    user_id=users["nora"].id, group_id=team.id, source=Source.local
                )
            )
        assert (await request("nora", "runs?team=Editors"))["items"] == []
        assert (await request("jane", "runs?team=Nobody"))["items"] == []
        assert await request("jane", "runs", body=start, key=key) == initial
        assert await request("jane", url, body=data, key=submit_key) == signed
        assert (await request("emily", "tasks"))["items"] == []
        attempts = []
        signers = ("ben", "mary")
        for signer in signers:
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
        # The loser's task closed with the step, whichever signer came second.
        assert [r["type"] for r in results if r["status"] == 409] == [
            problem_type("activation_closed")
        ]
        parallel = (await request("jane", run))["active_steps"]
        assert [(s["id"], s["name"], s["waiting_on"]) for s in parallel] == [
            ("alice_task", "Alice's task", [person("alice")]),
            ("joe_task", "Joe's task", [person("joe")]),
        ]
        for signer in signers:
            assert (await request(signer, "tasks"))["items"] == []
        for name, expected in [
            ("alice", ["joe_task"]),
            ("joe", ["finalise"]),
            ("emily", []),
        ]:
            (task,) = (await request(name, "tasks"))["items"]
            if name == "emily":
                visible = await request(name, values)
                assert visible["steps"] == {
                    "alice_task": {"result": "Private alice"},
                    "joe_task": {"result": "Private joe"},
                }
                assert visible["names"] == {
                    "alice_task": "Alice's task",
                    "joe_task": "Joe's task",
                }
            else:
                assert (await request(name, values))["steps"] == draft_values
            target = f"tasks/{task['id']}/submissions"
            payload = {"head_seq": task["head_seq"]}
            if name == "emily":
                payload["data"] = {"deliverable": "Private result"}
            else:
                payload["data"] = {
                    "result": f"Private {name}",
                    "private": "Private notes",
                }
            updated = await request(name, target, body=payload)
            assert steps(updated) == expected
            assert (await request("ben", run + "/replay"))["mismatches"] == []
            if name == "alice":
                assert (await request("emily", "tasks"))["items"] == []
        finished = await request("jane", run)
        assert finished["status"] == "completed"
        assert (await request("jane", values))["steps"] == {
            **draft_values,
            "finalise": {"deliverable": "Private result"},
        }
        assert (await request("joe", values))["steps"] == {
            "joe_task": {"result": "Private joe", "private": "Private notes"}
        }
        # Both signers were assigned, so they see the run, even the one who lost.
        for signer in signers:
            assert (await request(signer, values))["steps"] == {}
        assert (await request("alice", values))["steps"]["joe_task"] == {
            "result": "Private joe"
        }
        assert finished["definition_id"] == definition["id"]
        newest = await request("jane", "runs", body={"definition_id": second["id"]})
        assert newest["definition_id"] == second["id"]
        await request("mary", run + "/events", 404)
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
            task.submitted_seq = 1
        assert (await request("jane", values))["steps"]["draft"] is None
        report = await request("ben", run + "/replay")
        assert report["head_seq"] == finished["head_seq"]
        assert report["mismatches"] == ["activations", "run", "tasks"]
        assert await request("ben", run + "/replay") == report
        assert all(event["definition_version"] == 1 for event in history["items"])
        first, last = history["items"][0], history["items"][-1]
        assert first["type"] == "RunStarted"
        assert first["actor_id"] == str(users["jane"].id)
        assert first["session_id"] is not None
        assert last["type"] == "RunCompleted"
        assert last["actor_id"] is None
        assert last["session_id"] is None
        assert all(
            datetime.fromisoformat(event["recorded_at"]) == NOW
            for event in history["items"]
        )
        assert [event["seq"] for event in history["items"]] == list(
            range(1, updated["head_seq"] + 1)
        )

    try:
        asyncio.run(exercise())
    finally:
        reader.dispose()
