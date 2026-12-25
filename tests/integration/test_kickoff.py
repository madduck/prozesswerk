"""Start runs with kickoff data and list the definitions a caller may start."""

import asyncio
import json
from io import BytesIO
from pathlib import Path
from typing import Any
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
from prozesswerk.db.runs import Activation, DataRecord, Event, Run

from .test_api import AUTH, HEADERS, NOW, SESSIONS

_EXAMPLE = Path("examples/team-signoff/bundle/process.bpmn").read_text(encoding="utf-8")
_RULE = '<pw:startRule kind="person" ref="jane"/>'
_START = '<startEvent id="start"/>'
_EMPTY = '<pw:participant name="empty" group="Empty"/>'
_FORM: dict[str, object] = {
    "type": "object",
    "required": ["note"],
    "properties": {
        "note": {"type": "string", "maxLength": 200},
        "first_participant": {
            "type": "string",
            "maxLength": 16,
            "enum": ["jane", "finance", "empty"],
        },
    },
}


def _bundle(
    *,
    name: str = "Team sign-off",
    rule: str = _RULE,
    form: dict[str, object] | None = None,
    actors: str = _EMPTY,
    variant: str,
) -> bytes:
    """Build a bundle from the example, varying only the parts under test.

    The variant comment makes each upload a distinct bundle, so a new version
    is created rather than the existing one returned.
    """
    start = _START
    if form is not None:
        start = (
            '<startEvent id="start"><extensionElements><pw:startForm>'
            f"{json.dumps(form)}</pw:startForm></extensionElements></startEvent>"
        )
    xml = (
        _EXAMPLE.replace(_START, start)
        .replace(_RULE, rule)
        .replace('name="Team sign-off"', f'name="{name}"')
        .replace("</pw:participants>", f"{actors}</pw:participants>")
        .replace("<definitions ", f"<!-- {variant} --><definitions ", 1)
    )
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", xml)
    return data.getvalue()


class _Api:
    """Send requests as a named user, each in a fresh application instance."""

    def __init__(self, engine: Engine, users: dict[str, User]) -> None:
        self.engine = engine
        self.users = users

    def __call__(
        self,
        name: str,
        method: str,
        path: str,
        status: int = 200,
        *,
        body: dict[str, object] | None = None,
        upload: bytes | None = None,
        content: str | None = None,
    ) -> dict[str, Any]:
        token = issue_access(SESSIONS, self.users[name].id, uuid4(), at=NOW)
        headers = {
            **HEADERS,
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": str(uuid4()),
        }
        app = create_app(self.engine, AUTH, SESSIONS, clock=lambda: NOW)

        async def send() -> httpx2.Response:
            async with httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app),
                base_url="https://example.org/api/v1/",
                headers=headers,
            ) as client:
                if upload is not None:
                    return await client.post(
                        path,
                        content=upload,
                        headers={"Content-Type": "application/zip"},
                    )
                if content is not None:
                    return await client.request(
                        method,
                        path,
                        content=content,
                        headers={"Content-Type": "application/json"},
                    )
                return await client.request(method, path, json=body)

        response = asyncio.run(send())
        assert response.status_code == status, response.text
        return response.json()


@pytest.fixture
def api(app_database: Engine) -> _Api:
    """Create the people and groups the example process names."""
    names = ["jane", "joe", "alice", "emily", "ben"]
    users = {name: User(display_name=name) for name in names}
    with Session(app_database, expire_on_commit=False) as db, db.begin():
        designers, finance, empty, starters = (
            Group(name=name) for name in ("Designers", "Finance", "Empty", "Starters")
        )
        db.add_all([designers, finance, empty, starters, *users.values()])
        db.flush()
        for name, user in users.items():
            db.add(Identity(user_id=user.id, provider="local", subject=name))
        db.add_all(
            [
                GroupMembership(
                    user_id=users["jane"].id, group_id=designers.id, source=Source.local
                ),
                GroupMembership(
                    user_id=users["ben"].id, group_id=finance.id, source=Source.local
                ),
            ]
        )
    return _Api(app_database, users)


def _runs(engine: Engine) -> list[Run]:
    with Session(engine) as db:
        return list(db.exec(select(Run)))


@pytest.mark.story("US-RUN-01")
def test_kickoff_validates_and_chooses_the_first_participant(api: _Api) -> None:
    """Kickoff data is validated, recorded, and can choose the first actor."""
    api("jane", "POST", "definitions", upload=_bundle(form=_FORM, variant="a"))
    definition = api("jane", "GET", "definitions?limit=1")["items"][0]
    start = {"definition_id": definition["id"]}
    assert definition["start_form"] == _FORM
    api("joe", "POST", "runs", 403, body={**start, "kickoff": {"note": "x"}})
    missing = api("jane", "POST", "runs", 422, body={**start, "kickoff": {}})
    assert missing["fields"] == {"note": "required"}
    refused = {"note": "x", "first_participant": "joe"}
    invalid = api("jane", "POST", "runs", 422, body={**start, "kickoff": refused})
    assert invalid["fields"] == {"first_participant": "enum"}
    unresolved = {"note": "x", "first_participant": "empty"}
    api("jane", "POST", "runs", 422, body={**start, "kickoff": unresolved})
    assert _runs(api.engine) == []

    chosen = {"note": "x", "first_participant": "finance"}
    run = api("jane", "POST", "runs", body={**start, "kickoff": chosen})["id"]
    (task,) = api("ben", "GET", f"tasks?run={run}")["items"]
    assert task["step_id"] == "draft"
    assert api("jane", "GET", f"tasks?run={run}")["items"] == []

    with Session(api.engine) as db:
        stored = db.get_one(Run, UUID(run))
        started = db.exec(
            select(Event).where(Event.run_id == stored.id, Event.type == "RunStarted")
        ).one()
    assert stored.kickoff_ref is not None
    assert started.payload["kickoff_ref"] == str(stored.kickoff_ref)
    reader = create_engine(api.engine.url.set(username="reader"), hide_parameters=True)
    try:
        with Session(reader) as db:
            record = db.get_one(DataRecord, stored.kickoff_ref)
    finally:
        reader.dispose()
    assert record.kind == "kickoff"
    assert record.body == chosen


@pytest.mark.story("US-RUN-01")
def test_definitions_without_a_start_form_take_no_kickoff(api: _Api) -> None:
    """A definition with no start form refuses kickoff data and needs none."""
    api("jane", "POST", "definitions", upload=_bundle(variant="plain"))
    definition = api("jane", "GET", "definitions?limit=1")["items"][0]
    start = {"definition_id": definition["id"]}
    assert definition["start_form"] is None
    refused = {"note": "x"}
    refusal = api("jane", "POST", "runs", 422, body={**start, "kickoff": refused})
    assert refusal["fields"] == {"note": "unexpected"}
    api("jane", "POST", "runs", body=start)
    assert len(_runs(api.engine)) == 1


@pytest.mark.story("US-RUN-01")
def test_replay_agrees_with_a_run_that_has_kickoff_data(api: _Api) -> None:
    """Replay rebuilds the kickoff reference from `RunStarted`."""
    with Session(api.engine) as db, db.begin():
        auditors = Group(name="Auditors")
        db.add(auditors)
        db.flush()
        db.add(
            GroupMembership(
                user_id=api.users["alice"].id,
                group_id=auditors.id,
                source=Source.local,
            )
        )
    definition = api(
        "jane", "POST", "definitions", upload=_bundle(form=_FORM, variant="replay")
    )
    run = api(
        "jane",
        "POST",
        "runs",
        body={"definition_id": definition["id"], "kickoff": {"note": "x"}},
    )["id"]
    assert api("alice", "GET", f"runs/{run}/replay")["mismatches"] == []


@pytest.mark.story("US-RUN-01")
@pytest.mark.parametrize("value", [r'"\ud800"', "NaN", "1e999"])
@pytest.mark.parametrize("command", ["start", "submit"])
def test_values_postgresql_cannot_store_are_refused(
    api: _Api, command: str, value: str
) -> None:
    """Python’s JSON parser accepts these values, but JSONB does not."""
    api("jane", "POST", "definitions", upload=_bundle(form=_FORM, variant="a"))
    definition = api("jane", "GET", "definitions?limit=1")["items"][0]
    if command == "start":
        path = "runs"
        content = (
            f'{{"definition_id": "{definition["id"]}", "kickoff": {{"note": {value}}}}}'
        )
    else:
        kickoff = {"note": "x", "first_participant": "jane"}
        body = {"definition_id": definition["id"], "kickoff": kickoff}
        run = api("jane", "POST", "runs", body=body)["id"]
        (task,) = api("jane", "GET", f"tasks?run={run}")["items"]
        path = f"tasks/{task['id']}/submissions"
        content = f'{{"head_seq": {task["head_seq"]}, "data": {{"summary": {value}}}}}'
    refused = api("jane", "POST", path, 422, content=content)
    assert refused["type"] == problem_type("invalid_request")


@pytest.mark.story("US-AUD-02")
def test_replay_agrees_when_the_starter_chose_who_goes_first(api: _Api) -> None:
    """The choice is a form value, so the event that opens the step records it."""
    with Session(api.engine) as db, db.begin():
        admins = db.exec(select(Group).where(Group.name == "Administrators")).one()
        db.add(
            GroupMembership(
                user_id=api.users["alice"].id, group_id=admins.id, source=Source.local
            )
        )
    api("jane", "POST", "definitions", upload=_bundle(form=_FORM, variant="chosen"))
    definition = api("jane", "GET", "definitions?limit=1")["items"][0]
    kickoff = {"note": "x", "first_participant": "finance"}
    body = {"definition_id": definition["id"], "kickoff": kickoff}
    run = api("jane", "POST", "runs", body=body)["id"]
    assert api("alice", "GET", f"runs/{run}/replay")["mismatches"] == []
    # Another participant than the recorded one is still found.
    with Session(api.engine) as db, db.begin():
        db.exec(select(Activation)).one().participant = "empty"
    assert api("alice", "GET", f"runs/{run}/replay")["mismatches"] == ["activations"]
