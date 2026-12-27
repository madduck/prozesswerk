"""Block a step, and follow the path for it (ADR-0040, ADR-0127)."""

from io import BytesIO
from typing import Any
from zipfile import ZipFile

import pytest
from sqlmodel import Session, col, select

from prozesswerk.api.problems import problem_type
from prozesswerk.db.identity import Group, GroupMembership, Source
from prozesswerk.db.runs import Event
from prozesswerk.notifications.delivery import envelope

from .test_kickoff import _Api, api  # noqa: F401
from .test_reverts import _Run

# Jane drafts. Joe and Emily vote. After a block, Ben fixes what they found.
_PROCESS = """<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
             xmlns:pw="https://prozesswerk.example/ns" id="blocks"
             targetNamespace="https://prozesswerk.example/examples">
  <process id="blocks" name="Blocks" isExecutable="true">
    <extensionElements>
      <pw:participants>
        <pw:participant name="ben" person="ben"/>
        <pw:participant name="panel">
          <pw:member person="joe"/><pw:member person="emily"/>
        </pw:participant>
        <pw:participant name="jane" person="jane"/>
      </pw:participants>
      <pw:startRule kind="person" ref="jane"/>
    </extensionElements>
    <startEvent id="start"/>
    <sequenceFlow id="f0" sourceRef="start" targetRef="draft"/>
    <userTask id="draft" name="Draft"><extensionElements>
      <pw:actor source="starter"/>
    </extensionElements></userTask>
    <sequenceFlow id="f1" sourceRef="draft" targetRef="vote"/>
    <userTask id="vote" name="Vote"><extensionElements>
      <pw:actor source="participant" ref="panel"/>
      <pw:quorum expr="all"/><pw:veto/><pw:proxy/>
      <pw:form>{"type": "object", "required": ["note"],
        "properties": {"note": {"type": "string", "maxLength": 20}}}</pw:form>
    </extensionElements></userTask>
    <sequenceFlow id="f2" sourceRef="vote" targetRef="voted"/>
    <exclusiveGateway id="voted"/>
    <sequenceFlow id="yes" sourceRef="voted" targetRef="publish" pw:outcome="ok"/>
    <sequenceFlow id="no" sourceRef="voted" targetRef="NO" pw:outcome="veto"/>
    <userTask id="publish" name="Publish"><extensionElements>
      <pw:actor source="starter"/>
    </extensionElements></userTask>
    <sequenceFlow id="f3" sourceRef="publish" targetRef="done"/>
    <endEvent id="done" name="Published"/>
    <userTask id="fix" name="Fix"><extensionElements>
      <pw:actor source="participant" ref="ben"/>
    </extensionElements></userTask>
    <sequenceFlow id="f4" sourceRef="fix" targetRef="rejected"/>
    <endEvent id="rejected" name="Rejected"/>
  </process>
</definitions>
"""
_FIX = _PROCESS.replace('"NO"', '"fix"')
# The run goes back to the draft instead, and nothing needs the fix.
_BACK = _PROCESS.replace('"NO"', '"draft"').replace(
    _PROCESS[_PROCESS.index('    <userTask id="fix"') : _PROCESS.index("  </process>")],
    "",
)
_COUNT = {"data": {"note": "Fine"}}
_BLOCK = {"choice": "veto", "reason": "No total"}


class _Votes(_Run):
    """A run in which people can also vote."""

    def answer(
        self, name: str, body: dict[str, object], status: int = 200, by: str = ""
    ) -> dict[str, Any]:
        """Send an answer for the person's task, by default from that person."""
        (task,) = self.client(name, "GET", f"tasks?run={self.id}")["items"]
        path = f"tasks/{task['id']}/submissions"
        body = {"head_seq": task["head_seq"], **body}
        return self.client(by or name, "POST", path, status, body=body)

    def votes(self, reader: str) -> list[tuple[str, str, str | None]]:
        """Return who voted, how, and the reasons that the reader sees."""
        return [
            (vote["display_name"], vote["choice"], vote["reason"])
            for item in self.seen(reader)["items"]
            if item["step_id"] == "vote"
            for vote in item["done_by"]
        ]

    def certain(self) -> dict[str, bool]:
        return {step["id"]: step["certain"] for step in self.seen()["upcoming"]}


def _started(client: _Api, xml: str, *, draft: bool = True) -> _Votes:
    """Start a run as Jane. Alice administers."""
    with Session(client.engine) as db, db.begin():
        admins = db.exec(select(Group).where(Group.name == "Administrators")).one()
        db.add(
            GroupMembership(
                user_id=client.users["alice"].id,
                group_id=admins.id,
                source=Source.local,
            )
        )
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", xml)
    definition = client("jane", "POST", "definitions", upload=data.getvalue())
    started = client("jane", "POST", "runs", body={"definition_id": definition["id"]})
    run = _Votes(client, started["id"])
    if draft:
        run.do("jane", "draft")
    return run


@pytest.mark.story("US-RUN-29")
def test_a_block_takes_its_own_path(api: _Api) -> None:  # noqa: F811
    run = _started(api, _FIX)
    assert run.certain() == {"publish": False, "fix": False}
    assert all(task["can_block"] for task in run.client("joe", "GET", "tasks")["items"])

    # Joe blocks, and Emily is still asked.
    run.answer("joe", _BLOCK)
    assert run.state() == {"draft": "done", "vote": "open", "publish": "-", "fix": "-"}
    run.answer("emily", _COUNT)
    assert run.state() == {"draft": "done", "vote": "done", "fix": "open"}

    # Ben, who now has to act on it, reads why. Emily does not.
    (task,) = run.client("ben", "GET", f"tasks?run={run.id}")["items"]
    assert (task["can_block"], task["returned"]) == (False, None)
    joe = {"id": str(run.client.users["joe"].id), "display_name": "joe"}
    assert task["unapproved"] == {
        "step_id": "vote",
        "step_name": "Vote",
        "outcome": "veto",
        "answers": [{"by": joe, "choice": "veto", "reason": "No total"}],
    }
    block = ("joe", "veto", "No total")
    for reader in ("ben", "jane", "alice"):
        assert run.votes(reader) == [block, ("emily", "count", None)]
    # The others on the run see who has voted, but only their own vote.
    assert run.votes("joe") == [block, ("emily", None, None)]
    assert run.votes("emily") == [("joe", None, None), ("emily", "count", None)]

    run.do("ben", "fix")
    shown = run.client("jane", "GET", f"runs/{run.id}")
    assert (shown["status"], shown["results"]) == ("completed", ["Rejected"])
    assert run.state() == {"draft": "done", "vote": "done", "fix": "done"}


@pytest.mark.story("US-RUN-18")
def test_an_archived_completed_run_keeps_its_result(api: _Api) -> None:  # noqa: F811
    """Archiving hides a completed run and changes nothing else about it."""
    run = _started(api, _FIX)
    run.answer("joe", _BLOCK)
    path = f"runs/{run.id}/archive"
    refused = run.client("alice", "POST", path, 409)
    assert refused["type"] == problem_type("run_not_cancelled")
    run.answer("emily", _COUNT)
    run.do("ben", "fix")
    before = run.client("jane", "GET", f"runs/{run.id}")
    progress = run.state()

    archived = run.client("alice", "POST", path)
    assert archived == before | {
        "status": "archived",
        "head_seq": before["head_seq"] + 1,
    }
    # `state` also checks the run against its events.
    assert run.state() == progress
    assert run.client("jane", "GET", "runs")["items"] == []
    assert run.client("jane", "GET", "runs?archived=true")["items"] == [archived]
    # It cannot go back any more.
    refused = run.back("jane", "draft", 409)
    assert refused["type"] == problem_type("run_not_running")


@pytest.mark.story("US-RUN-29")
def test_an_approved_vote_takes_the_other_path(api: _Api) -> None:  # noqa: F811
    run = _started(api, _FIX)
    run.answer("joe", _COUNT)
    run.answer("emily", _COUNT)
    assert run.state() == {"draft": "done", "vote": "done", "publish": "open"}
    (task,) = run.client("jane", "GET", f"tasks?run={run.id}")["items"]
    assert task["unapproved"] is None
    assert run.client("jane", "GET", f"runs/{run.id}")["results"] == []
    run.do("jane", "publish")
    assert run.client("jane", "GET", f"runs/{run.id}")["results"] == ["Published"]


@pytest.mark.story("US-RUN-29")
def test_a_block_sends_the_run_back(api: _Api) -> None:  # noqa: F811
    run = _started(api, _BACK)
    # A block only repeats the draft, so publishing still follows.
    assert run.certain() == {"publish": True}
    run.answer("emily", _COUNT)
    run.answer("joe", _BLOCK)
    assert run.state() == {"draft": "open", "vote": "-", "publish": "-"}

    (task,) = run.client("jane", "GET", f"tasks?run={run.id}")["items"]
    assert task["returned"] is None
    assert [
        (b["by"]["display_name"], b["reason"]) for b in task["unapproved"]["answers"]
    ] == [("joe", "No total")]
    (back,) = run.seen("emily")["reverts"]
    assert back["by"] is back["reason"] is back["undone_by"] is None
    assert (back["step_id"], back["step_name"]) == ("draft", "Draft")
    assert (back["blocked_step_id"], back["blocked_step_name"]) == ("vote", "Vote")
    assert back["blocked_outcome"] == "veto"
    # Undoing it would only bring back the block.
    assert run.seen("alice")["reverts"][0]["can_undo"] is False
    assert run.undo("alice", 409)["type"] == problem_type("no_revert")

    # The next round starts afresh, with the same people.
    run.do("jane", "draft")
    run.answer("joe", _COUNT)
    run.answer("emily", _COUNT)
    run.do("jane", "publish")
    assert run.state() == {"draft": "done", "vote": "done", "publish": "done"}

    # A person can still send it back, and undo that.
    run.back("jane", "publish")
    assert run.client("jane", "GET", f"runs/{run.id}")["results"] == []
    assert run.undo("jane")["results"] == ["Published"]


@pytest.mark.story("US-RUN-29")
def test_what_a_block_needs(api: _Api) -> None:  # noqa: F811
    run = _started(api, _FIX)
    refused = run.answer("joe", {"choice": "veto"}, 422)
    assert refused["fields"] == {"reason": "required"}
    # A block answers no form.
    run.answer("joe", {**_BLOCK, **_COUNT}, 422)
    # Nobody else may answer for Joe, except an administrator.
    run.answer("joe", _BLOCK, 404, by="emily")
    run.answer("joe", _BLOCK)
    run.answer("emily", _BLOCK, by="alice")
    voters = [
        (vote["display_name"], vote["proxy"])
        for item in run.seen()["items"]
        for vote in item["done_by"]
        if vote["choice"] == "veto"
    ]
    assert voters == [("joe", False), ("emily", True)]
    # Not every step can be blocked.
    run.answer("ben", _BLOCK, 403)


@pytest.mark.story("US-RUN-29")
def test_a_finished_vote_can_be_taken_back(api: _Api) -> None:  # noqa: F811
    """Sending back by hand works across the paths."""
    run = _started(api, _FIX)
    run.answer("emily", _COUNT)
    run.answer("joe", _BLOCK)
    run.back("joe", "vote")
    assert run.state() == {"draft": "done", "vote": "open", "publish": "-", "fix": "-"}
    run.undo("joe")
    assert run.state() == {"draft": "done", "vote": "done", "fix": "open"}


@pytest.mark.story("US-RUN-29")
def test_webhooks_do_not_get_the_reason(api: _Api) -> None:  # noqa: F811
    run = _started(api, _BACK)
    run.answer("emily", _COUNT)
    run.answer("joe", _BLOCK)
    with Session(run.client.engine) as db:
        events = db.exec(select(Event).order_by(col(Event.seq))).all()
    sent = b"".join(envelope("Blocks", "hook", event) for event in events)
    assert b"veto" in sent
    assert b"No total" not in sent


# Joe and Emily vote on what Jane wrote, while Ben does something else.
_BRANCHES = """<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
             xmlns:pw="https://prozesswerk.example/ns" id="branches"
             targetNamespace="https://prozesswerk.example/examples">
  <process id="branches" name="Branches" isExecutable="true">
    <extensionElements>
      <pw:participants>
        <pw:participant name="ben" person="ben"/>
        <pw:participant name="panel">
          <pw:member person="joe"/><pw:member person="emily"/>
        </pw:participant>
        <pw:participant name="jane" person="jane"/>
      </pw:participants>
      <pw:startRule kind="person" ref="jane"/>
    </extensionElements>
    <startEvent id="start"/>
    <sequenceFlow id="f0" sourceRef="start" targetRef="draft"/>
    <userTask id="draft"><extensionElements>
      <pw:actor source="starter"/></extensionElements></userTask>
    <sequenceFlow id="f1" sourceRef="draft" targetRef="fork"/>
    <parallelGateway id="fork"/>
    <sequenceFlow id="f2" sourceRef="fork" targetRef="write"/>
    <sequenceFlow id="f3" sourceRef="fork" targetRef="other"/>
    <userTask id="write"><extensionElements>
      <pw:actor source="starter"/></extensionElements></userTask>
    <sequenceFlow id="f4" sourceRef="write" targetRef="vote"/>
    <userTask id="vote" name="Vote"><extensionElements>
      <pw:actor source="participant" ref="panel"/><pw:quorum expr="all"/><pw:veto/>
    </extensionElements></userTask>
    <sequenceFlow id="f5" sourceRef="vote" targetRef="voted"/>
    <exclusiveGateway id="voted"/>
    <sequenceFlow id="yes" sourceRef="voted" targetRef="join" pw:outcome="ok"/>
    <sequenceFlow id="no" sourceRef="voted" targetRef="TARGET" pw:outcome="veto"/>
    <userTask id="other"><extensionElements>
      <pw:actor source="participant" ref="ben"/></extensionElements></userTask>
    <sequenceFlow id="f6" sourceRef="other" targetRef="join"/>
    <parallelGateway id="join"/>
    <sequenceFlow id="f7" sourceRef="join" targetRef="end"/>
    <endEvent id="end"/>
  </process>
</definitions>
"""


@pytest.mark.story("US-RUN-29")
@pytest.mark.parametrize("finished", [False, True])
@pytest.mark.parametrize(
    ("target", "other"), [("write", None), ("draft", "-")], ids=["branch", "both"]
)
def test_a_block_beside_another_branch(
    api: _Api,  # noqa: F811
    target: str,
    other: str | None,
    finished: bool,
) -> None:
    """The other branch stands, unless the run goes back to before it began."""
    run = _started(api, _BRANCHES.replace("TARGET", target))
    for _ in range(2):  # Blocked twice, so the run goes back twice.
        run.do("jane", "write")
        if finished and run.state()["other"] == "open":
            run.do("ben", "other")
        run.answer("joe", {"choice": "veto", "reason": "No total"})
        run.answer("emily", {})
        state = run.state()
        assert state[target] == "open"
        assert state["vote"] == "-"
        assert state["other"] == (other or ("done" if finished else "open"))
        if target == "draft":
            run.do("jane", "draft")
    # By hand it works as before, and can be undone, but not what the block did.
    before = run.state()
    run.back("jane", "draft")
    run.undo("jane")
    assert run.state() == before
    assert run.undo("alice", 409)["type"] == problem_type("no_revert")
    run.do("jane", "write")
    if run.state()["other"] == "open":
        run.do("ben", "other")
    run.answer("joe", {})
    run.answer("emily", {})
    run.state()
    assert run.client("jane", "GET", f"runs/{run.id}")["status"] == "completed"


@pytest.mark.story("US-RUN-29")
def test_the_reason_stays_when_the_next_step_is_redone(api: _Api) -> None:  # noqa: F811
    run = _started(api, _FIX)
    run.answer("emily", _COUNT)
    run.answer("joe", _BLOCK)
    run.do("ben", "fix")
    run.back("jane", "fix")
    (task,) = run.client("ben", "GET", f"tasks?run={run.id}")["items"]
    assert task["returned"]["reason"] == "Wrong sum"
    assert [block["reason"] for block in task["unapproved"]["answers"]] == ["No total"]
    assert ("joe", "veto", "No total") in run.votes("ben")
    # A new vote settles it, and the old reason is not shown as the present one.
    run.back("jane", "vote")
    run.answer("emily", _COUNT)
    run.answer("joe", {"choice": "veto", "reason": "Still no total"})
    (task,) = run.client("ben", "GET", f"tasks?run={run.id}")["items"]
    assert [block["reason"] for block in task["unapproved"]["answers"]] == [
        "Still no total"
    ]


@pytest.mark.story("US-RUN-29")
def test_the_reason_is_shown_behind_a_join(api: _Api) -> None:  # noqa: F811
    """Ben's branch finishes last, but the block is still why Jane cleans up."""
    source = (
        _BRANCHES.replace("TARGET", "either")
        .replace(
            'sourceRef="voted" targetRef="join"', 'sourceRef="voted" targetRef="either"'
        )
        .replace(
            'sourceRef="join" targetRef="end"', 'sourceRef="join" targetRef="tidy"'
        )
        .replace(
            '    <endEvent id="end"/>',
            """    <exclusiveGateway id="either"/>
    <sequenceFlow id="g0" sourceRef="either" targetRef="join"/>
    <userTask id="tidy"><extensionElements>
      <pw:actor source="starter"/></extensionElements></userTask>
    <sequenceFlow id="g1" sourceRef="tidy" targetRef="end"/>
    <endEvent id="end"/>""",
        )
    )
    run = _started(api, source)
    run.do("jane", "write")
    run.answer("joe", {"choice": "veto", "reason": "No total"})
    run.answer("emily", {})
    assert run.state()["tidy"] == "-"
    run.do("ben", "other")
    (task,) = run.client("jane", "GET", f"tasks?run={run.id}")["items"]
    assert (task["step_id"], task["unapproved"]["answers"][0]["reason"]) == (
        "tidy",
        "No total",
    )
