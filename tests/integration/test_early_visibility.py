"""See a running run before a declared step opens (ADR-0106)."""

from io import BytesIO
from zipfile import ZipFile

import pytest
from sqlmodel import Session, select

from prozesswerk.db.identity import Group, GroupMembership, Source, User
from prozesswerk.processes import queries

from .test_kickoff import _Api, api  # noqa: F401

_PROCESS = """<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
             xmlns:pw="https://prozesswerk.example/ns" id="early-visibility"
             targetNamespace="https://prozesswerk.example/examples">
  <process id="early_visibility" name="Early visibility" isExecutable="true">
    <extensionElements>
      <pw:participants>
        <pw:participant name="jane" person="jane"/>
        <pw:participant name="finance" group="Finance"/>
        <pw:participant name="emily" person="emily"/>
      </pw:participants>
      <pw:startRule kind="person" ref="jane"/>
    </extensionElements>
    <startEvent id="start"/>
    <sequenceFlow id="f0" sourceRef="start" targetRef="draft"/>
    <userTask id="draft" name="Draft">
      <extensionElements>
        <pw:actor source="participant" ref="jane"/>
        <pw:completion expr="one"/>
      </extensionElements>
    </userTask>
    <sequenceFlow id="f1" sourceRef="draft" targetRef="signoff"/>
    <userTask id="signoff" name="Sign-off">
      <extensionElements>
        <pw:actor source="participant" ref="finance"/>
        <pw:completion expr="one"/>
      </extensionElements>
    </userTask>
    <sequenceFlow id="f2" sourceRef="signoff" targetRef="finalise"/>
    <userTask id="finalise" name="Finalise">
      <extensionElements>
        <pw:actor source="participant" ref="emily"/>
        <pw:completion expr="one"/>
      </extensionElements>
    </userTask>
    <sequenceFlow id="f3" sourceRef="finalise" targetRef="end"/>
    <endEvent id="end"/>
  </process>
</definitions>
"""


def _bundle() -> bytes:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", _PROCESS)
    return data.getvalue()


def _submit(client: _Api, user: str, run_id: str) -> None:
    """Submit the user's only waiting task with the run's current revision."""
    (task,) = client(user, "GET", f"tasks?run={run_id}")["items"]
    head = client(user, "GET", f"runs/{run_id}")["head_seq"]
    client(
        user,
        "POST",
        f"tasks/{task['id']}/submissions",
        body={"head_seq": head, "data": {}},
    )


def _join(client: _Api, group: str, user: str) -> None:
    """Add a local member to a group directly in the database."""
    with Session(client.engine) as db, db.begin():
        target = db.exec(select(Group).where(Group.name == group)).one()
        db.add(
            GroupMembership(
                user_id=client.users[user].id, group_id=target.id, source=Source.local
            )
        )


def _listed(client: _Api, user: str) -> list[str]:
    return [run["id"] for run in client(user, "GET", "runs")["items"]]


@pytest.fixture
def run(api: _Api) -> tuple[_Api, str]:  # noqa: F811
    """Deploy the process, make Ben an administrator, and start a run as Jane.

    Finance holds Ben and Joe. Emily is declared for the last step only.
    """
    with Session(api.engine) as db, db.begin():
        admins = db.exec(select(Group).where(Group.name == "Administrators")).one()
        db.add(
            GroupMembership(
                user_id=api.users["ben"].id, group_id=admins.id, source=Source.local
            )
        )
    _join(api, "Finance", "joe")
    api("jane", "POST", "definitions", upload=_bundle())
    definition = api("jane", "GET", "definitions?limit=1")["items"][0]
    run_id = api("jane", "POST", "runs", body={"definition_id": definition["id"]})["id"]
    return api, run_id


@pytest.mark.story("US-DIS-01")
@pytest.mark.story("US-DIS-05")
def test_declared_people_and_group_members_see_the_run_until_their_step_opens(
    run: tuple[_Api, str],
) -> None:
    """Emily and Joe see the run before their steps open; late Alice does not."""
    client, run_id = run
    assert client("emily", "GET", f"runs/{run_id}")["id"] == run_id
    assert client("joe", "GET", f"runs/{run_id}")["id"] == run_id
    assert run_id in _listed(client, "emily")
    assert run_id in _listed(client, "joe")
    client("alice", "GET", f"runs/{run_id}", 404)
    assert run_id not in _listed(client, "alice")

    _submit(client, "jane", run_id)
    _join(client, "Finance", "alice")
    client("alice", "GET", f"runs/{run_id}", 404)
    assert run_id not in _listed(client, "alice")
    with Session(client.engine) as db:
        assert queries.notified(db, client.users["joe"].id, run_id)
        assert not queries.notified(db, client.users["alice"].id, run_id)


@pytest.mark.story("US-DIS-01")
def test_a_cancelled_run_is_no_longer_visible_through_declarations(
    run: tuple[_Api, str],
) -> None:
    """Cancelling the run ends early visibility for declared people."""
    client, run_id = run
    client("emily", "GET", f"runs/{run_id}")
    client("ben", "POST", f"runs/{run_id}/cancel", body={"reason": "Superseded"})
    client("emily", "GET", f"runs/{run_id}", 404)
    assert run_id not in _listed(client, "emily")


@pytest.mark.story("US-DIS-01")
def test_deactivated_people_lose_early_visibility(run: tuple[_Api, str]) -> None:
    """A deactivated person or group member no longer sees the run before their step opens."""
    client, run_id = run
    client("emily", "GET", f"runs/{run_id}")
    client("joe", "GET", f"runs/{run_id}")
    with Session(client.engine) as db, db.begin():
        for name in ("emily", "joe"):
            db.get_one(User, client.users[name].id).is_active = False
    client("emily", "GET", f"runs/{run_id}", 404)
    client("joe", "GET", f"runs/{run_id}", 404)
    assert run_id not in _listed(client, "emily")
    assert run_id not in _listed(client, "joe")
