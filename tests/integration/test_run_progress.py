"""Follow a run: finished, open and coming steps, and the people on them."""

from io import BytesIO
from typing import Any
from zipfile import ZipFile

import pytest
from sqlmodel import Session, select

from prozesswerk.db.identity import Group, GroupMembership, Source

from .test_kickoff import _Api, api  # noqa: F401

# The steps stand in another order than they run in, as an edited file may have them.
_PROCESS = """<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
             xmlns:pw="https://prozesswerk.example/ns" id="progress"
             targetNamespace="https://prozesswerk.example/examples">
  <process id="progress" name="Progress" isExecutable="true">
    <extensionElements>
      <pw:participants>
        <pw:participant name="jane" person="jane"/>
        <pw:participant name="finance" group="Finance"/>
        <pw:participant name="emily" person="emily"/>
      </pw:participants>
      <pw:startRule kind="person" ref="jane"/>
    </extensionElements>
    <userTask id="publish">
      <extensionElements><pw:actor source="starter"/></extensionElements>
    </userTask>
    <userTask id="check" name="Check">
      <extensionElements>
        <pw:actor source="participant" ref="emily"/><pw:proxy/>
      </extensionElements>
    </userTask>
    <userTask id="approve" name="Approve">
      <extensionElements>
        <pw:actor source="participant" ref="finance"/><pw:completion expr="all"/>
      </extensionElements>
    </userTask>
    <startEvent id="start"/>
    <userTask id="draft" name="Draft">
      <extensionElements><pw:actor source="starter"/></extensionElements>
    </userTask>
    <parallelGateway id="split"/>
    <parallelGateway id="join"/>
    <endEvent id="end"/>
    <sequenceFlow id="f0" sourceRef="start" targetRef="draft"/>
    <sequenceFlow id="f1" sourceRef="draft" targetRef="split"/>
    <sequenceFlow id="f2" sourceRef="split" targetRef="approve"/>
    <sequenceFlow id="f3" sourceRef="split" targetRef="check"/>
    <sequenceFlow id="f4" sourceRef="approve" targetRef="join"/>
    <sequenceFlow id="f5" sourceRef="check" targetRef="join"/>
    <sequenceFlow id="f6" sourceRef="join" targetRef="publish"/>
    <sequenceFlow id="f7" sourceRef="publish" targetRef="end"/>
  </process>
</definitions>
"""


@pytest.fixture
def run(api: _Api) -> tuple[_Api, str]:  # noqa: F811
    """Start a run as Jane. Ben and Joe are Finance, and Alice administers."""
    with Session(api.engine) as db, db.begin():
        for person, name in (("joe", "Finance"), ("alice", "Administrators")):
            group = db.exec(select(Group).where(Group.name == name)).one()
            db.add(
                GroupMembership(
                    user_id=api.users[person].id,
                    group_id=group.id,
                    source=Source.local,
                )
            )
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", _PROCESS)
    definition = api("jane", "POST", "definitions", upload=data.getvalue())
    started = api("jane", "POST", "runs", body={"definition_id": definition["id"]})
    return api, started["id"]


def _submit(client: _Api, name: str, run_id: str) -> None:
    (task,) = client(name, "GET", f"tasks?run={run_id}")["items"]
    client(
        name,
        "POST",
        f"tasks/{task['id']}/submissions",
        body={"head_seq": task["head_seq"]},
    )


def _progress(client: _Api, name: str, run_id: str) -> tuple[list[Any], list[str]]:
    """Return each activation in short, and the names of the steps to come."""
    seen = client(name, "GET", f"runs/{run_id}/activations")
    assert seen["head_seq"] == client(name, "GET", f"runs/{run_id}")["head_seq"]
    short = [
        (
            item["step_id"],
            item["status"],
            [person["display_name"] for person in item["waiting_on"]],
            [
                person["display_name"] + (" by proxy" if person["proxy"] else "")
                for person in item["done_by"]
            ],
        )
        for item in seen["items"]
    ]
    for item in seen["items"]:
        assert (item["closed_at"] is not None) == (item["status"] == "done")
        assert item["deadline_at"] is None
    return short, [step["id"] for step in seen["upcoming"]]


@pytest.mark.story("US-RUN-26")
def test_everyone_on_a_run_follows_its_progress(run: tuple[_Api, str]) -> None:
    """Steps come in the order of the flow, and finished people stay on them."""
    client, run_id = run
    # Emily's step is still ahead, and she sees what everyone else sees.
    assert _progress(client, "emily", run_id) == (
        [("draft", "open", ["jane"], [])],
        ["approve", "check", "publish"],
    )
    first = client("jane", "GET", f"runs/{run_id}/activations")
    assert first["items"][0]["step_name"] == "Draft"
    assert first["upcoming"][-1] == {
        "id": "publish",
        "name": None,
        "certain": True,
    }

    _submit(client, "jane", run_id)
    _submit(client, "joe", run_id)
    expected = [
        ("draft", "done", [], ["jane"]),
        ("approve", "open", ["ben"], ["joe"]),
        ("check", "open", ["emily"], []),
    ]
    for name in ("jane", "ben", "joe", "emily", "alice"):
        assert _progress(client, name, run_id) == (expected, ["publish"])

    # An administrator records the check for Emily, which the progress says.
    (check,) = [
        task
        for task in client("alice", "GET", f"runs/{run_id}/tasks")["items"]
        if task["step_id"] == "check"
    ]
    client(
        "alice",
        "POST",
        f"tasks/{check['id']}/submissions",
        body={"head_seq": check["head_seq"], "reason": "Emily is away"},
    )
    _submit(client, "ben", run_id)
    _submit(client, "jane", run_id)
    assert _progress(client, "joe", run_id) == (
        [
            ("draft", "done", [], ["jane"]),
            ("approve", "done", [], ["joe", "ben"]),
            ("check", "done", [], ["emily by proxy"]),
            ("publish", "done", [], ["jane"]),
        ],
        [],
    )


@pytest.mark.story("US-RUN-26")
def test_a_cancelled_run_stops_and_has_nothing_to_come(run: tuple[_Api, str]) -> None:
    client, run_id = run
    _submit(client, "jane", run_id)
    _submit(client, "joe", run_id)
    client("alice", "POST", f"runs/{run_id}/cancel", body={"reason": "Superseded"})
    stopped = (
        [
            ("draft", "done", [], ["jane"]),
            ("approve", "stopped", [], ["joe"]),
            ("check", "stopped", [], []),
        ],
        [],
    )
    assert _progress(client, "jane", run_id) == stopped
    client("alice", "POST", f"runs/{run_id}/archive")
    assert _progress(client, "alice", run_id) == stopped


@pytest.mark.story("US-RUN-26")
def test_progress_gives_nobody_access_to_a_run(run: tuple[_Api, str]) -> None:
    """After the run, Emily was only declared for a step that never opened."""
    client, run_id = run
    client("alice", "POST", f"runs/{run_id}/cancel", body={"reason": "Superseded"})
    client("emily", "GET", f"runs/{run_id}/activations", 404)
    missing = "0195f0a0-0000-7000-8000-000000000001"
    client("jane", "GET", f"runs/{missing}/activations", 404)
