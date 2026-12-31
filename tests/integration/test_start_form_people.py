"""Pick people in a start form, and share its values with the steps that ask for them."""

from io import BytesIO
from pathlib import Path
from uuid import UUID
from zipfile import ZipFile

import pytest
from sqlalchemy import create_engine
from sqlmodel import Session, select

from prozesswerk.db.identity import Group, GroupMembership, Source, User
from prozesswerk.db.runs import Event, Run, RunAppointee
from prozesswerk.processes.deliverables import deliverables
from prozesswerk.schemas import Deliverables

from .test_kickoff import _Api, api  # noqa: F401

_EXAMPLE = Path("examples/assign-work/bundle/process.bpmn").read_text(encoding="utf-8")


def _bundle(xml: str = _EXAMPLE) -> bytes:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", xml)
    return data.getvalue()


@pytest.fixture
def board(api: _Api) -> tuple[_Api, dict[str, str]]:  # noqa: F811
    """Put Ben and Emily on the Technical Board, and make Alice an auditor."""
    with Session(api.engine) as db, db.begin():
        for name, members in {
            "Technical Board": ["ben", "emily"],
            "Auditors": ["alice"],
        }.items():
            group = Group(name=name)
            db.add(group)
            db.flush()
            for member in members:
                db.add(
                    GroupMembership(
                        user_id=api.users[member].id,
                        group_id=group.id,
                        source=Source.local,
                    )
                )
    return api, {name: str(user.id) for name, user in api.users.items()}


@pytest.mark.story("US-RUN-22")
def test_the_person_picked_at_start_gets_the_first_task(
    board: tuple[_Api, dict[str, str]],
) -> None:
    """The pick is recorded in the first event, and replay agrees with it."""
    client, ids = board
    definition = client("jane", "POST", "definitions", upload=_bundle())["id"]
    picked = {"responsible": [ids["emily"]]}
    run = client(
        "ben", "POST", "runs", body={"definition_id": definition, "kickoff": picked}
    )["id"]

    (task,) = client("emily", "GET", f"tasks?run={run}")["items"]
    assert task["step_id"] == "do_work"
    assert client("ben", "GET", f"tasks?run={run}")["items"] == []
    with Session(client.engine) as db:
        events = {
            event.type: event.payload
            for event in db.exec(select(Event).where(Event.run_id == UUID(run)))
        }
        (appointee,) = db.exec(select(RunAppointee)).all()
    assert events["RunStarted"]["schema_version"] == 2
    assert events["RunStarted"]["named"] == picked
    assert events["StepActivated"]["source"] == {
        "step": "start",
        "field": "responsible",
    }
    assert (str(appointee.user_id), appointee.first_seq) == (ids["emily"], 1)
    assert client("alice", "GET", f"runs/{run}/replay")["mismatches"] == []


@pytest.mark.story("US-RUN-22")
def test_only_active_members_can_be_picked_at_start(
    board: tuple[_Api, dict[str, str]],
) -> None:
    """A stranger or a deactivated member is refused, and no run is created."""
    client, ids = board
    definition = client("jane", "POST", "definitions", upload=_bundle())["id"]
    with Session(client.engine) as db, db.begin():
        db.get_one(User, UUID(ids["emily"])).is_active = False
    for person, code in [
        (ids["joe"], "not_member"),
        (ids["emily"], "not_member"),
        ("nobody", "not_member"),
    ]:
        refused = client(
            "ben",
            "POST",
            "runs",
            422,
            body={"definition_id": definition, "kickoff": {"responsible": [person]}},
        )
        assert refused["fields"] == {"responsible": code}
    missing = client("ben", "POST", "runs", 422, body={"definition_id": definition})
    assert missing["fields"] == {"responsible": "required"}
    with Session(client.engine) as db:
        assert db.exec(select(Run)).all() == []


def test_a_person_picked_twice_gets_one_task(
    board: tuple[_Api, dict[str, str]],
) -> None:
    """A form without `uniqueItems` may repeat a person, who still acts once."""
    client, ids = board
    xml = _EXAMPLE.replace('"maxItems": 1', '"maxItems": 2')
    definition = client("jane", "POST", "definitions", upload=_bundle(xml))["id"]
    twice = {"responsible": [ids["emily"], ids["emily"]]}
    run = client(
        "ben", "POST", "runs", body={"definition_id": definition, "kickoff": twice}
    )["id"]
    assert len(client("emily", "GET", f"tasks?run={run}")["items"]) == 1
    assert client("alice", "GET", f"runs/{run}/replay")["mismatches"] == []


@pytest.mark.story("US-RUN-22")
def test_only_a_starter_sees_whom_they_can_pick(
    board: tuple[_Api, dict[str, str]],
) -> None:
    """Only someone who may start the version sees its candidates, in list and detail."""
    client, ids = board
    deployed = client("jane", "POST", "definitions", upload=_bundle())
    with Session(client.engine) as db, db.begin():
        db.get_one(User, UUID(ids["emily"])).is_active = False

    (offered,) = client("ben", "GET", "definitions?startable=true")["items"]
    assert offered["candidates"] == {
        "responsible": [{"id": ids["ben"], "display_name": "ben"}]
    }
    assert client("joe", "GET", "definitions?startable=true")["items"] == []
    assert deployed["candidates"] == {}
    for name, seen in [("ben", offered["candidates"]), ("joe", {})]:
        (listed,) = client(name, "GET", "definitions")["items"]
        assert listed["candidates"] == {}
        shown = client(name, "GET", f"definitions/{deployed['id']}")
        assert shown["candidates"] == seen

    newer = _bundle(_EXAMPLE.replace("What to do", "Task"))
    client("jane", "POST", "definitions", upload=newer)
    superseded = client("ben", "GET", f"definitions/{deployed['id']}")
    assert superseded["candidates"] == {}


@pytest.mark.story("US-RUN-23")
@pytest.mark.story("US-RUN-25")
def test_a_step_reads_only_the_start_values_it_declares(
    board: tuple[_Api, dict[str, str]],
) -> None:
    """The actor reads the note while the task waits, and the starter reads all of it."""
    client, ids = board
    xml = _EXAMPLE.replace(
        '<startEvent id="start">', '<startEvent id="start" name="Request">'
    ).replace('"title": "What to do",', '"title": "What to do", "format": "uri",')
    definition = client("jane", "POST", "definitions", upload=_bundle(xml))["id"]

    def start(**values: object) -> str:
        kickoff = {"responsible": [ids["emily"]], **values}
        body = {"definition_id": definition, "kickoff": kickoff}
        return client("ben", "POST", "runs", body=body)["id"]

    reader = create_engine(
        client.engine.url.set(username="reader"), hide_parameters=True
    )

    def read(name: str, run: str) -> Deliverables:
        with Session(client.engine) as db:
            return deliverables(db, reader, UUID(ids[name]), UUID(run))

    run = start(note="https://example.org/brief")
    (task,) = client("emily", "GET", f"tasks?run={run}")["items"]
    assert task["inputs"] == [{"step": "start", "field": "note"}]
    try:
        # `responsible` is not declared as an input, so it stays out.
        shown = read("emily", run)
        assert shown.steps == {"start": {"note": "https://example.org/brief"}}
        assert shown.names == {"start": "Request"}
        # The title of `responsible` stays out with its value.
        assert shown.labels == {"start": {"note": "What to do"}}
        assert shown.links == {"start": ["note"]}
        # The starter reads the values they wrote, as they read their submissions.
        assert read("ben", run).steps == {
            "start": {
                "note": "https://example.org/brief",
                "responsible": [ids["emily"]],
            }
        }
        # An auditor sees the run, with no records to read.
        assert read("alice", run).steps == {}
        with pytest.raises(LookupError):
            read("joe", run)
        assert read("emily", start()).steps == {"start": {}}

        submission = {"head_seq": task["head_seq"], "data": {}}
        client("emily", "POST", f"tasks/{task['id']}/submissions", body=submission)
        assert read("emily", run).steps == {}
    finally:
        reader.dispose()
