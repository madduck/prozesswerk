"""Complete ordinary work when every actor has submitted (ADR-0062)."""

from io import BytesIO
from zipfile import ZipFile

import pytest
from sqlmodel import Session, select

from prozesswerk.db.identity import Group, GroupMembership, Source
from prozesswerk.db.runs import Activation

from .test_kickoff import _Api, api  # noqa: F401

_PROCESS = """<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
             xmlns:pw="https://prozesswerk.example/ns" id="team-review"
             targetNamespace="https://prozesswerk.example/examples">
  <process id="team_review" name="Team review" isExecutable="true">
    <extensionElements>
      <pw:participants>
        <pw:participant name="reviewers" group="Reviewers"/>
      </pw:participants>
      <pw:startRule kind="group" ref="reviewers"/>
    </extensionElements>
    <startEvent id="start"/>
    <sequenceFlow id="f0" sourceRef="start" targetRef="review"/>
    <userTask id="review" name="Review">
      <extensionElements>
        <pw:actor source="participant" ref="reviewers"/>
        <pw:completion expr="all"/>
      </extensionElements>
    </userTask>
    <sequenceFlow id="f1" sourceRef="review" targetRef="end"/>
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


@pytest.fixture
def run(api: _Api) -> tuple[_Api, str]:  # noqa: F811
    """Deploy the process, add Jane and Emily to Reviewers, and start a run as Jane."""
    with Session(api.engine) as db, db.begin():
        reviewers = Group(name="Reviewers")
        auditors = Group(name="Auditors")
        db.add_all([reviewers, auditors])
        db.flush()
        db.add_all(
            [
                GroupMembership(
                    user_id=api.users["jane"].id,
                    group_id=reviewers.id,
                    source=Source.local,
                ),
                GroupMembership(
                    user_id=api.users["emily"].id,
                    group_id=reviewers.id,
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
    run_id = api("jane", "POST", "runs", body={"definition_id": definition["id"]})["id"]
    return api, run_id


def test_step_completes_only_after_every_actor_submits(run: tuple[_Api, str]) -> None:
    """One submission leaves the step open; the second completes it."""
    client, run_id = run
    _submit(client, "jane", run_id)
    assert client("jane", "GET", f"runs/{run_id}")["status"] == "running"

    _submit(client, "emily", run_id)
    assert client("jane", "GET", f"runs/{run_id}")["status"] == "completed"
    with Session(client.engine) as db:
        (activation,) = db.exec(select(Activation)).all()
    assert activation.completion_expr == "all"
    assert activation.completion_result == 2
    assert activation.close_reason == "completion"


def test_replay_of_an_all_completion_run_has_no_mismatch(
    run: tuple[_Api, str],
) -> None:
    """Replay agrees with the recorded run before and after the step completes."""
    client, run_id = run
    _submit(client, "jane", run_id)
    assert client("alice", "GET", f"runs/{run_id}/replay")["mismatches"] == []

    _submit(client, "emily", run_id)
    assert client("alice", "GET", f"runs/{run_id}/replay")["mismatches"] == []
