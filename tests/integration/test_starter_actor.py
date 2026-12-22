"""Assign a step to the run's starter, and the next step to a named person."""

from io import BytesIO
from zipfile import ZipFile

import pytest
from sqlmodel import Session, select

from prozesswerk.db.identity import Group, GroupMembership, Source
from prozesswerk.db.runs import Activation

from .test_kickoff import _Api, api  # noqa: F401

_PROCESS = """<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
             xmlns:pw="https://prozesswerk.example/ns" id="starter-actor"
             targetNamespace="https://prozesswerk.example/examples">
  <process id="starter_actor" name="Starter actor" isExecutable="true">
    <extensionElements>
      <pw:participants>
        <pw:participant name="finance" group="Finance"/>
        <pw:participant name="judge" person="jane"/>
      </pw:participants>
      <pw:startRule kind="group" ref="finance"/>
    </extensionElements>
    <startEvent id="start"/>
    <sequenceFlow id="f0" sourceRef="start" targetRef="draft"/>
    <userTask id="draft" name="Draft">
      <extensionElements>
        <pw:actor source="starter"/>
        <pw:completion expr="one"/>
      </extensionElements>
    </userTask>
    <sequenceFlow id="f1" sourceRef="draft" targetRef="review"/>
    <userTask id="review" name="Review">
      <extensionElements>
        <pw:actor source="participant" ref="judge"/>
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


@pytest.mark.story("US-RUN-01")
def test_starter_takes_the_first_step_and_a_participant_the_next(
    api: _Api,  # noqa: F811
) -> None:
    """The starter is the only actor of step 1, and step 2 goes to its participant."""
    api("jane", "POST", "definitions", upload=_bundle())
    definition = api("jane", "GET", "definitions?limit=1")["items"][0]
    run = api("ben", "POST", "runs", body={"definition_id": definition["id"]})["id"]
    (task,) = api("ben", "GET", f"tasks?run={run}")["items"]
    assert task["step_id"] == "draft"
    assert api("jane", "GET", f"tasks?run={run}")["items"] == []

    head = api("ben", "GET", f"runs/{run}")["head_seq"]
    api(
        "ben",
        "POST",
        f"tasks/{task['id']}/submissions",
        body={"head_seq": head, "data": {}},
    )
    (review,) = api("jane", "GET", f"tasks?run={run}")["items"]
    assert review["step_id"] == "review"
    head = api("jane", "GET", f"runs/{run}")["head_seq"]
    api(
        "jane",
        "POST",
        f"tasks/{review['id']}/submissions",
        body={"head_seq": head, "data": {}},
    )
    assert api("jane", "GET", f"runs/{run}")["status"] == "completed"
    with Session(api.engine) as db, db.begin():
        auditors = Group(name="Auditors")
        db.add(auditors)
        db.flush()
        alice = api.users["alice"].id
        db.add(
            GroupMembership(user_id=alice, group_id=auditors.id, source=Source.local)
        )
    assert api("alice", "GET", f"runs/{run}/replay")["mismatches"] == []

    with Session(api.engine) as db:
        activations = db.exec(
            select(Activation)
            .where(Activation.run_id == run)
            .order_by(Activation.caused_by_seq)
        ).all()
    assert [(a.step_id, a.actor_source, a.participant) for a in activations] == [
        ("draft", "starter", None),
        ("review", "participant", "judge"),
    ]
