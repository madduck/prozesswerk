"""Name people in a form, choose a lead from them, and let the lead act later."""

from io import BytesIO
from uuid import UUID
from zipfile import ZipFile

import pytest
from sqlmodel import Session, select

from prozesswerk.db.identity import Group, GroupMembership, Source, User
from prozesswerk.db.runs import Activation, Event, RunAppointee
from prozesswerk.processes import queries

from .test_kickoff import _Api, api  # noqa: F401

_FORM = (
    '{"type": "object", "required": ["people", "lead"], "properties": {'
    '"people": {"type": "array", "minItems": 1, "maxItems": 3, "uniqueItems": true,'
    ' "items": {"type": "string", "maxLength": 36}, "x-pw-people": "finance"},'
    '"lead": {"type": "string", "maxLength": 36, "x-pw-person": "people"}}}'
)
_PROCESS = f"""<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
             xmlns:pw="https://prozesswerk.example/ns" id="participant-selection"
             targetNamespace="https://prozesswerk.example/examples">
  <process id="participant_selection" name="Participant selection" isExecutable="true">
    <extensionElements>
      <pw:participants>
        <pw:participant name="finance" group="Finance"/>
      </pw:participants>
      <pw:startRule kind="group" ref="finance"/>
    </extensionElements>
    <startEvent id="start"/>
    <sequenceFlow id="f0" sourceRef="start" targetRef="name_people"/>
    <userTask id="name_people" name="Name people">
      <extensionElements>
        <pw:actor source="starter"/>
        <pw:completion expr="one"/>
        <pw:form>{_FORM}</pw:form>
        <pw:proxy/>
      </extensionElements>
    </userTask>
    <sequenceFlow id="f1" sourceRef="name_people" targetRef="review"/>
    <userTask id="review" name="Review">
      <extensionElements>
        <pw:actor source="field" step="name_people" field="lead"/>
        <pw:completion expr="one"/>
      </extensionElements>
    </userTask>
    <sequenceFlow id="f2" sourceRef="review" targetRef="end"/>
    <endEvent id="end"/>
  </process>
</definitions>
"""


def _bundle() -> bytes:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", _PROCESS)
    return data.getvalue()


@pytest.fixture
def run(api: _Api) -> tuple[_Api, str, dict[str, str]]:  # noqa: F811
    """Deploy the process, add Jane and Emily to Finance, and start a run as Ben."""
    with Session(api.engine) as db, db.begin():
        finance = db.exec(select(Group).where(Group.name == "Finance")).one()
        auditors = Group(name="Auditors")
        db.add(auditors)
        db.flush()
        db.add_all(
            [
                GroupMembership(
                    user_id=api.users["jane"].id,
                    group_id=finance.id,
                    source=Source.local,
                ),
                GroupMembership(
                    user_id=api.users["emily"].id,
                    group_id=finance.id,
                    source=Source.local,
                ),
                GroupMembership(
                    user_id=api.users["alice"].id,
                    group_id=auditors.id,
                    source=Source.local,
                ),
            ]
        )
    api("jane", "POST", "definitions", upload=_bundle())
    definition = api("jane", "GET", "definitions?limit=1")["items"][0]
    run_id = api("ben", "POST", "runs", body={"definition_id": definition["id"]})["id"]
    ids = {name: str(user.id) for name, user in api.users.items()}
    return api, run_id, ids


def _name_people(
    client: _Api, run_id: str, data: dict[str, object], status: int = 200
) -> dict[str, object]:
    """Submit the naming step as its starter, with the run's current revision."""
    (task,) = client("ben", "GET", f"tasks?run={run_id}")["items"]
    head = client("ben", "GET", f"runs/{run_id}")["head_seq"]
    return client(
        "ben",
        "POST",
        f"tasks/{task['id']}/submissions",
        status,
        body={"head_seq": head, "data": data},
    )


@pytest.mark.story("US-RUN-19")
@pytest.mark.story("US-RUN-20")
def test_named_people_and_the_chosen_lead_act_later(
    run: tuple[_Api, str, dict[str, str]],
) -> None:
    """Only chosen people may be named, and the lead becomes the later actor."""
    client, run_id, ids = run
    refused = _name_people(
        client, run_id, {"people": [ids["joe"]], "lead": ids["joe"]}, 422
    )
    assert refused["fields"] == {"people": "not_member"}
    lead_outside = _name_people(
        client, run_id, {"people": [ids["ben"], ids["jane"]], "lead": ids["joe"]}, 422
    )
    assert lead_outside["fields"] == {"lead": "not_member"}
    repeated = _name_people(
        client, run_id, {"people": [ids["jane"], ids["jane"]], "lead": ids["jane"]}, 422
    )
    assert repeated["fields"] == {"people": "uniqueItems"}

    _name_people(
        client,
        run_id,
        {"people": [ids["ben"], ids["jane"]], "lead": ids["jane"]},
    )
    (review,) = client("jane", "GET", f"tasks?run={run_id}")["items"]
    assert review["step_id"] == "review"
    assert client("ben", "GET", f"tasks?run={run_id}")["items"] == []

    with Session(client.engine) as db:
        named = db.exec(
            select(RunAppointee.user_id).where(RunAppointee.run_id == UUID(run_id))
        ).all()
        submitted = db.exec(
            select(Event).where(
                Event.run_id == UUID(run_id), Event.type == "TaskSubmitted"
            )
        ).one()
        activations = db.exec(
            select(Event).where(
                Event.run_id == UUID(run_id), Event.type == "StepActivated"
            )
        ).all()
        (activated,) = [e for e in activations if e.payload["step"] == "review"]
        lead = db.exec(select(Activation).where(Activation.step_id == "review")).one()
    assert set(named) == {UUID(ids["ben"]), UUID(ids["jane"])}
    named_ids = {u for names in submitted.payload["named"].values() for u in names}
    assert named_ids == {ids["ben"], ids["jane"]}
    assert activated.payload["actor_source"] == "field"
    assert activated.payload["actors"] == [ids["jane"]]
    assert lead.actor_source == "field" and lead.participant is None

    assert client("alice", "GET", f"runs/{run_id}/replay")["mismatches"] == []
    client(
        "jane",
        "POST",
        f"tasks/{review['id']}/submissions",
        body={
            "head_seq": client("jane", "GET", f"runs/{run_id}")["head_seq"],
            "data": {},
        },
    )
    assert client("jane", "GET", f"runs/{run_id}")["status"] == "completed"


@pytest.mark.story("US-RUN-19")
def test_an_inactive_person_cannot_be_named(
    run: tuple[_Api, str, dict[str, str]],
) -> None:
    """A deactivated person is outside the pool, so naming them is refused."""
    client, run_id, ids = run
    with Session(client.engine) as db, db.begin():
        db.get_one(User, UUID(ids["jane"])).is_active = False
    refused = _name_people(
        client, run_id, {"people": [ids["ben"], ids["jane"]], "lead": ids["ben"]}, 422
    )
    assert refused["fields"] == {"people": "not_member"}
    assert client("ben", "GET", f"tasks?run={run_id}")["items"]


@pytest.mark.story("US-DIS-01")
@pytest.mark.story("US-DIS-05")
def test_named_people_see_the_run_and_the_actor_sees_the_pool(
    run: tuple[_Api, str, dict[str, str]],
) -> None:
    """A Finance member sees the run before naming; a named person does too; a stranger does not."""
    client, run_id, ids = run
    assert client("emily", "GET", f"runs/{run_id}")["id"] == run_id
    client("joe", "GET", f"runs/{run_id}", 404)
    (task,) = client("ben", "GET", f"tasks?run={run_id}")["items"]
    shown = client("ben", "GET", f"tasks/{task['id']}")
    assert set(shown["candidates"]) == {"people", "lead"}
    pool = {ids["ben"], ids["jane"], ids["emily"]}
    assert {person["id"] for person in shown["candidates"]["people"]} == pool
    client("joe", "GET", f"tasks/{task['id']}", 404)

    _name_people(
        client,
        run_id,
        {"people": [ids["ben"], ids["jane"], ids["emily"]], "lead": ids["jane"]},
    )
    assert client("emily", "GET", f"runs/{run_id}")["id"] == run_id
    assert [run["id"] for run in client("emily", "GET", "runs")["items"]] == [run_id]
    client("joe", "GET", f"runs/{run_id}", 404)
    with Session(client.engine) as db:
        assert queries.participates(db, UUID(ids["emily"]), UUID(run_id))
        assert not queries.participates(db, UUID(ids["joe"]), UUID(run_id))
    (review,) = client("jane", "GET", f"tasks?run={run_id}")["items"]
    assert client("jane", "GET", f"tasks/{review['id']}")["candidates"] == {}


@pytest.mark.story("US-RUN-15")
@pytest.mark.story("US-RUN-16")
def test_an_administrator_picks_people_for_an_absent_person(
    run: tuple[_Api, str, dict[str, str]],
) -> None:
    """The run's open tasks name the pool to an administrator, and not to an auditor."""
    client, run_id, ids = run
    with Session(client.engine) as db, db.begin():
        admins = db.exec(select(Group).where(Group.name == "Administrators")).one()
        db.add(
            GroupMembership(
                user_id=client.users["joe"].id, group_id=admins.id, source=Source.local
            )
        )
    (seen,) = client("alice", "GET", f"runs/{run_id}/tasks")["items"]
    assert seen["candidates"] == {}

    (task,) = client("joe", "GET", f"runs/{run_id}/tasks")["items"]
    pool = [
        {"id": ids[name], "display_name": name} for name in ("ben", "emily", "jane")
    ]
    assert task["candidates"] == {"people": pool, "lead": pool}
    client(
        "joe",
        "POST",
        f"tasks/{task['id']}/submissions",
        body={
            "head_seq": task["head_seq"],
            "data": {"people": [ids["jane"]], "lead": ids["jane"]},
            "reason": "Ben is away",
        },
    )
    (review,) = client("joe", "GET", f"runs/{run_id}/tasks")["items"]
    assert (review["actor"]["display_name"], review["candidates"]) == ("jane", {})
