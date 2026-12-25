"""Name several chosen people as one participant, without a group (ADR-0115)."""

from io import BytesIO
from zipfile import ZipFile

import pytest
from sqlmodel import Session

from prozesswerk.api.problems import problem_type
from prozesswerk.db.identity import User

from .test_kickoff import _Api, api  # noqa: F401

_PROCESS = """<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
             xmlns:pw="https://prozesswerk.example/ns" id="people-lists"
             targetNamespace="https://prozesswerk.example/examples">
  <process id="people_lists" name="Gift for Mary" isExecutable="true">
    <extensionElements>
      <pw:participants>
        <pw:participant name="designer" person="jane"/>
        <pw:participant name="party">
          <pw:member person="joe"/>
          <pw:member person="emily"/>
        </pw:participant>
      </pw:participants>
      <pw:startRule kind="people" ref="party"/>
    </extensionElements>
    <startEvent id="start"/>
    <sequenceFlow id="f0" sourceRef="start" targetRef="draft"/>
    <userTask id="draft" name="Draft">
      <extensionElements>
        <pw:actor source="participant" ref="designer"/>
        <pw:completion expr="one"/>
      </extensionElements>
    </userTask>
    <sequenceFlow id="f1" sourceRef="draft" targetRef="collect"/>
    <userTask id="collect" name="Collect">
      <extensionElements>
        <pw:actor source="participant" ref="party"/>
        <pw:completion expr="one"/>
      </extensionElements>
    </userTask>
    <sequenceFlow id="f2" sourceRef="collect" targetRef="end"/>
    <endEvent id="end"/>
  </process>
</definitions>
"""


def _bundle(process: str = _PROCESS) -> bytes:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", process)
    return data.getvalue()


def _tasks(client: _Api, user: str, run_id: str) -> list[dict[str, object]]:
    return client(user, "GET", f"tasks?run={run_id}")["items"]


def _listed(client: _Api, user: str) -> list[str]:
    return [run["id"] for run in client(user, "GET", "runs")["items"]]


@pytest.fixture
def deployed(api: _Api) -> tuple[_Api, str]:  # noqa: F811
    """Deploy the process as Jane and return its ID."""
    definition = api("jane", "POST", "definitions", upload=_bundle())
    return api, definition["id"]


@pytest.mark.story("US-DES-10")
def test_listed_people_may_start_and_others_may_not(deployed: tuple[_Api, str]) -> None:
    client, definition_id = deployed
    definition = client("jane", "GET", f"definitions/{definition_id}")
    assert definition["participants"] == {"designer": "person", "party": "people"}
    assert (definition["start_kind"], definition["start_ref"]) == ("people", "party")
    listed = client("joe", "GET", "definitions?startable=true&limit=50")["items"]
    assert definition_id in {item["id"] for item in listed}
    client("ben", "POST", "runs", 403, body={"definition_id": definition_id})
    client("alice", "POST", "runs", 403, body={"definition_id": definition_id})
    client("joe", "POST", "runs", body={"definition_id": definition_id})


@pytest.mark.story("US-DES-10")
def test_each_listed_person_is_assigned_the_step(deployed: tuple[_Api, str]) -> None:
    client, definition_id = deployed
    run_id = client("joe", "POST", "runs", body={"definition_id": definition_id})["id"]
    _submit_draft(client, run_id)
    assert [task["step_id"] for task in _tasks(client, "joe", run_id)] == ["collect"]
    assert [task["step_id"] for task in _tasks(client, "emily", run_id)] == ["collect"]
    assert _tasks(client, "ben", run_id) == []
    assert _tasks(client, "alice", run_id) == []


@pytest.mark.story("US-DES-10")
def test_listed_people_see_the_run_before_their_step_opens(
    deployed: tuple[_Api, str],
) -> None:
    client, definition_id = deployed
    run_id = client("joe", "POST", "runs", body={"definition_id": definition_id})["id"]
    assert run_id in _listed(client, "emily")
    client("emily", "GET", f"runs/{run_id}")
    client("ben", "GET", f"runs/{run_id}", 404)
    assert run_id not in _listed(client, "ben")


@pytest.mark.story("US-DES-10")
def test_a_deactivated_listed_person_is_left_out(deployed: tuple[_Api, str]) -> None:
    client, definition_id = deployed
    run_id = client("joe", "POST", "runs", body={"definition_id": definition_id})["id"]
    with Session(client.engine) as db, db.begin():
        db.get_one(User, client.users["emily"].id).is_active = False
    client("emily", "GET", f"runs/{run_id}", 404)
    assert run_id not in _listed(client, "emily")
    _submit_draft(client, run_id)
    assert [task["step_id"] for task in _tasks(client, "joe", run_id)] == ["collect"]
    assert _tasks(client, "emily", run_id) == []


@pytest.mark.story("US-DES-10")
def test_an_unknown_listed_person_is_refused_at_deployment(api: _Api) -> None:  # noqa: F811
    failed = api(
        "jane",
        "POST",
        "definitions",
        422,
        upload=_bundle(
            _PROCESS.replace(
                '<pw:member person="emily"/>', '<pw:member person="missing"/>'
            )
        ),
    )
    assert failed["type"] == problem_type("unknown_participant")
    assert failed["participant"] == "party"


def _submit_draft(client: _Api, run_id: str) -> None:
    """Submit the designer's draft with the run's current revision."""
    (task,) = _tasks(client, "jane", run_id)
    head = client("jane", "GET", f"runs/{run_id}")["head_seq"]
    client(
        "jane",
        "POST",
        f"tasks/{task['id']}/submissions",
        body={"head_seq": head, "data": {}},
    )
