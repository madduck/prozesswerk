"""Steps escalate when their due date passes (ADR-0131)."""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine, create_engine
from sqlmodel import Session, select

from prozesswerk.api.problems import problem_type
from prozesswerk.db.identity import Group, GroupMembership, Source, User
from prozesswerk.db.runs import Activation, Event, Run, Task
from prozesswerk.notifications.delivery import envelope
from prozesswerk.processes import escalation
from prozesswerk.processes.execution import escalate

from . import test_kickoff as kickoff
from .test_blocks import _started, _Votes
from .test_kickoff import _Api, api  # noqa: F401

# Jane drafts. Joe and Ben check within four hours, then Emily has two. After that
# Jane explains what happened.
_ASSIGN = '<pw:assign source="participant" ref="emily" within="PT2H"/>'
_LATE = '<sequenceFlow id="late" sourceRef="check_due" targetRef="explain"/>'
_PROCESS = f"""<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
             xmlns:pw="https://prozesswerk.example/ns" id="late"
             targetNamespace="https://prozesswerk.example/examples">
  <process id="late_check" name="Late" isExecutable="true">
    <extensionElements>
      <pw:participants>
        <pw:participant name="jane" person="jane"/>
        <pw:participant name="desk">
          <pw:member person="joe"/><pw:member person="ben"/>
        </pw:participant>
        <pw:participant name="emily" person="emily"/>
        <pw:participant name="nobody" group="Empty"/>
      </pw:participants>
      <pw:startRule kind="person" ref="jane"/>
    </extensionElements>
    <startEvent id="start"/>
    <sequenceFlow id="f0" sourceRef="start" targetRef="draft"/>
    <userTask id="draft" name="Draft"><extensionElements>
      <pw:actor source="starter"/>
    </extensionElements></userTask>
    <sequenceFlow id="f1" sourceRef="draft" targetRef="check"/>
    <userTask id="check" name="Check"><extensionElements>
      <pw:actor source="participant" ref="desk"/><pw:completion expr="all"/>
    </extensionElements></userTask>
    <boundaryEvent id="check_due" attachedToRef="check" cancelActivity="true">
      <extensionElements><pw:escalation>{_ASSIGN}</pw:escalation></extensionElements>
      <timerEventDefinition><timeDuration>PT4H</timeDuration></timerEventDefinition>
    </boundaryEvent>
    <sequenceFlow id="f2" sourceRef="check" targetRef="publish"/>
    <userTask id="publish" name="Publish"><extensionElements>
      <pw:actor source="starter"/>
    </extensionElements></userTask>
    <sequenceFlow id="f3" sourceRef="publish" targetRef="done"/>
    <endEvent id="done" name="Checked"/>
    {_LATE}
    <userTask id="explain" name="Explain"><extensionElements>
      <pw:actor source="starter"/>
    </extensionElements></userTask>
    <sequenceFlow id="f4" sourceRef="explain" targetRef="unchecked"/>
    <endEvent id="unchecked" name="Not checked"/>
  </process>
</definitions>
"""
_EXPLAIN = _PROCESS[
    _PROCESS.index('    <userTask id="explain"') : _PROCESS.index("  </process>")
]
# The run goes back to the draft instead.
_BACK = _PROCESS.replace(_LATE, _LATE.replace('"explain"', '"draft"')).replace(
    _EXPLAIN, ""
)
# Nothing ends the step.
_ONLY_ASSIGN = (
    _PROCESS.replace(_LATE, "")
    .replace(_EXPLAIN, "")
    .replace('cancelActivity="true"', 'cancelActivity="false"')
)
_ONLY_END = _PROCESS.replace(_ASSIGN, "").replace("<pw:escalation></pw:escalation>", "")


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Move the time of every request forward."""

    def forward(**by: float) -> datetime:
        monkeypatch.setattr(kickoff, "NOW", kickoff.NOW + timedelta(**by))
        return kickoff.NOW

    monkeypatch.setattr(kickoff, "NOW", kickoff.NOW)
    return forward


def _sweep(run: _Votes) -> None:
    escalation.sweep(run.client.engine, kickoff.NOW)


def _items(run: _Votes, step: str, reader: str = "alice") -> list[dict[str, Any]]:
    return [item for item in run.seen(reader)["items"] if item["step_id"] == step]


def _waiting(run: _Votes, step: str = "check") -> list[str]:
    return [p["display_name"] for p in _items(run, step)[-1]["waiting_on"]]


@pytest.mark.story("US-DES-04")
def test_other_people_get_the_step(
    api: _Api,  # noqa: F811
    clock: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    run = _started(api, _PROCESS)
    (task,) = run.client("joe", "GET", "tasks")["items"]
    assert (task["next_escalation"], task["handed_over"]) == ("assign", False)
    due = kickoff.NOW + timedelta(hours=4)
    assert datetime.fromisoformat(task["deadline_at"]) == due
    # Emily does not see the run before it is hers.
    run.client("emily", "GET", f"runs/{run.id}", 404)
    assert run.client("emily", "GET", "runs")["items"] == []
    run.do("joe", "check")

    clock(hours=3, minutes=59)
    _sweep(run)
    assert _waiting(run) == ["ben"]
    clock(minutes=1)
    _sweep(run)
    assert _waiting(run) == ["emily"]
    assert "Escalated activation" in caplog.text
    first, second = _items(run, "check")
    assert (first["status"], second["status"]) == ("handed_over", "open")
    assert [p["display_name"] for p in first["done_by"]] == ["joe"]
    assert (first["next_escalation"], second["next_escalation"]) == (None, "end")
    assert datetime.fromisoformat(second["deadline_at"]) == due + timedelta(hours=2)
    (task,) = run.client("emily", "GET", "tasks")["items"]
    assert (task["next_escalation"], task["handed_over"]) == ("end", True)
    assert run.client("ben", "GET", "tasks")["items"] == []

    # Her answer is enough. That of Joe no longer counts.
    run.do("emily", "check")
    assert run.state() == {"draft": "done", "check": "done", "publish": "open"}
    clock(days=9)
    _sweep(run)
    assert run.state()["publish"] == "open"


@pytest.mark.story("US-DES-04")
def test_the_step_ends(api: _Api, clock: Any) -> None:  # noqa: F811
    run = _started(api, _PROCESS)
    clock(hours=4)
    _sweep(run)
    clock(hours=2)
    _sweep(run)
    assert run.state() == {"draft": "done", "check": "done", "explain": "open"}
    ended = _items(run, "check")[-1]
    assert (ended["out_of_time"], ended["done_by"]) == (True, [])
    (task,) = run.client("jane", "GET", "tasks")["items"]
    assert (task["unapproved"]["outcome"], task["unapproved"]["answers"]) == (
        "deadline",
        [],
    )
    run.do("jane", "explain")
    assert run.client("jane", "GET", f"runs/{run.id}")["results"] == ["Not checked"]


@pytest.mark.story("US-DES-04")
def test_an_answer_after_the_due_date_is_refused(
    api: _Api,  # noqa: F811
    clock: Any,
) -> None:
    """The result does not depend on how soon the engine looks."""
    run = _started(api, _PROCESS)
    clock(hours=4)
    refused = run.answer("joe", {}, 409)
    assert refused["type"] == problem_type("deadline_passed")
    _sweep(run)
    run.do("emily", "check")
    assert run.state()["publish"] == "open"


@pytest.mark.story("US-DES-04")
def test_a_strategy_applies_once(api: _Api, clock: Any) -> None:  # noqa: F811
    """The path from the clock leads back, and the run does not go round for ever."""
    run = _started(api, _BACK)
    clock(hours=4)
    _sweep(run)
    clock(hours=2)
    _sweep(run)
    assert run.state() == {"draft": "open", "check": "-", "publish": "-"}
    (sent,) = run.seen("jane")["reverts"]
    assert (sent["by"], sent["blocked_outcome"]) == (None, "deadline")
    run.do("jane", "draft")
    # It stands as it did: Emily has it, and it is overdue. Nothing is left to do.
    (task,) = run.client("emily", "GET", "tasks")["items"]
    assert datetime.fromisoformat(task["deadline_at"]) == kickoff.NOW
    assert task["next_escalation"] is None
    clock(days=9)
    _sweep(run)
    run.do("emily", "check")
    assert run.state()["publish"] == "open"


@pytest.mark.story("US-DES-04")
def test_a_late_step_goes_to_others_when_it_opens_again(
    api: _Api,  # noqa: F811
    clock: Any,
) -> None:
    run = _started(api, _PROCESS)
    run.back("jane", "draft")
    clock(hours=9)
    run.do("jane", "draft")
    # The time of Joe and Ben has passed already. Emily gets time of her own.
    _sweep(run)
    assert _waiting(run) == ["emily"]
    # Sent back again, it is still hers, but her time does not end it unseen.
    run.back("jane", "draft")
    clock(hours=3)
    run.do("jane", "draft")
    _sweep(run)
    assert _waiting(run) == ["emily"]
    assert _items(run, "check")[-1]["next_escalation"] is None
    assert run.state()["check"] == "open"


@pytest.mark.story("US-DES-04")
def test_undoing_a_revert_does_not_end_a_step(api: _Api, clock: Any) -> None:  # noqa: F811
    run = _started(api, _ONLY_END)
    run.back("jane", "draft")
    clock(hours=5)
    run.undo("jane")
    _sweep(run)
    assert run.state()["check"] == "open"
    run.do("joe", "check")
    run.do("ben", "check")
    assert run.state()["publish"] == "open"

    # With time left, it still ends.
    run.back("jane", "check")
    assert _items(run, "check")[-1]["next_escalation"] is None


@pytest.mark.story("US-DES-04")
def test_a_date_that_has_passed_does_not_end_a_step(
    api: _Api,  # noqa: F811
    clock: Any,
) -> None:
    """A run can start after a fixed date."""
    xml = _ONLY_END.replace(
        "<timeDuration>PT4H</timeDuration>", "<timeDate>2020-01-01 10:00</timeDate>"
    ).replace("<process ", '<process pw:timeZone="UTC" ')
    run = _started(api, xml)
    _sweep(run)
    (item,) = _items(run, "check")
    assert (item["status"], item["next_escalation"]) == ("open", None)
    assert item["deadline_at"].startswith("2020-01-01")
    run.do("joe", "check")


@pytest.mark.story("US-DES-04")
def test_people_who_cannot_do_it_are_skipped(api: _Api, clock: Any) -> None:  # noqa: F811
    empty = '<pw:assign source="participant" ref="nobody" within="PT2H"/>'
    starter = '<pw:assign source="starter" within="PT1H"/>'
    run = _started(api, _ONLY_ASSIGN.replace(_ASSIGN, empty + starter + empty))
    clock(hours=4)
    _sweep(run)
    assert _waiting(run) == ["jane"]
    clock(hours=1)
    _sweep(run)
    # Nobody is left, so Jane keeps it and may still answer.
    (_, item) = _items(run, "check")
    assert (item["status"], item["next_escalation"]) == ("open", None)
    run.do("jane", "check")
    assert run.state()["publish"] == "open"
    with Session(run.client.engine) as db:
        fired = db.exec(select(Event).where(Event.type == "EscalationFired")).all()
    assert [e.payload["action"] for e in fired] == ["assign", "none"]


@pytest.mark.story("US-DES-04")
def test_too_few_people_are_skipped(api: _Api, clock: Any) -> None:  # noqa: F811
    run = _started(api, _PROCESS.replace('expr="all"', 'expr="count(2)"'))
    clock(hours=4)
    _sweep(run)
    assert run.state()["explain"] == "open"


@pytest.mark.story("US-DES-04")
def test_only_open_steps_of_running_runs_escalate(
    api: _Api,  # noqa: F811
    clock: Any,
) -> None:
    run = _started(api, _PROCESS)
    with Session(run.client.engine) as db:
        step = db.exec(select(Activation.id).where(Activation.step_id == "check")).one()
        assert escalation.overdue(db, kickoff.NOW) == []
        assert escalate(db, step, kickoff.NOW) is False
    body = {"reason": "Not needed"}
    run.client("alice", "POST", f"runs/{run.id}/cancel", body=body)
    clock(hours=4)
    with Session(run.client.engine) as db:
        assert escalation.overdue(db, kickoff.NOW) == []
        assert escalate(db, step, kickoff.NOW) is False


@pytest.mark.story("US-DES-04")
def test_one_stuck_run_does_not_stop_the_others(
    api: _Api,  # noqa: F811
    clock: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Nobody can do what follows the first run's step, until Jane is back."""
    run = _started(api, _ONLY_END)
    started = run.client("jane", "GET", f"runs/{run.id}")
    body = {"definition_id": started["definition_id"]}
    other = _Votes(api, run.client("jane", "POST", "runs", body=body)["id"])
    other.do("jane", "draft")
    with Session(api.engine) as db, db.begin():
        db.get_one(User, api.users["jane"].id).is_active = False
        # The other run only shows its due date.
        later = db.exec(
            select(Activation).where(
                Activation.run_id == UUID(other.id),
                Activation.step_id == "check",
            )
        ).one()
        later.escalation = None
    clock(hours=4)
    stuck: set[UUID] = set()
    with caplog.at_level(logging.ERROR):
        for _ in range(3):
            escalation.sweep(api.engine, kickoff.NOW, stuck=stuck)
    assert caplog.text.count("Cannot escalate activation") == 1
    assert _items(run, "check")[-1]["status"] == "open"
    with Session(api.engine) as db, db.begin():
        db.get_one(User, api.users["jane"].id).is_active = True
    _sweep(run)
    assert run.state()["explain"] == "open"


@pytest.mark.story("US-DES-04")
def test_a_webhook_hears_of_it(api: _Api, clock: Any) -> None:  # noqa: F811
    hook = '<pw:webhook name="alarm" events="EscalationFired::check"/>'
    run = _started(api, _PROCESS.replace("<pw:startRule", hook + "<pw:startRule"))
    clock(hours=4)
    _sweep(run)
    with Session(api.engine) as db:
        event = db.exec(select(Event).where(Event.type == "EscalationFired")).one()
        assert b'"check"' in envelope("Late", "alarm", event)


@pytest.mark.story("US-DES-04")
def test_the_server_watches_until_it_stops(
    api: _Api,  # noqa: F811
    clock: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    run = _started(api, _PROCESS)
    late = clock(hours=4)

    async def exercise(engine: Engine) -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(escalation.watch(engine, lambda: late, stop, 0.01))
        await asyncio.sleep(0.5)
        stop.set()
        await task

    asyncio.run(exercise(api.engine))
    assert _waiting(run) == ["emily"]
    away = create_engine("postgresql+psycopg://nobody@127.0.0.1:1/none")
    asyncio.run(exercise(away))
    assert caplog.text.count("Cannot look for overdue steps") == 1


_EMPTY = _ASSIGN.replace('"emily"', '"nobody"')


@pytest.mark.story("US-DES-04")
def test_a_late_step_does_not_end_when_nobody_can_take_over(
    api: _Api,  # noqa: F811
    clock: Any,
) -> None:
    """A step that ends must have been open while there was time."""
    run = _started(api, _PROCESS.replace(_ASSIGN, _EMPTY))
    run.back("jane", "draft")
    clock(hours=5)
    run.do("jane", "draft")
    _sweep(run)
    assert _waiting(run) == ["ben", "joe"]
    assert run.state()["check"] == "open"
    run.do("joe", "check")
    run.do("ben", "check")
    assert run.state()["publish"] == "open"


@pytest.mark.story("US-DES-04")
def test_an_undone_revert_does_not_end_a_step_that_nobody_takes_over(
    api: _Api,  # noqa: F811
    clock: Any,
) -> None:
    run = _started(api, _PROCESS.replace(_ASSIGN, _EMPTY))
    run.back("jane", "draft")
    clock(hours=5)
    run.undo("jane")
    _sweep(run)
    assert run.state()["check"] == "open"
    assert _waiting(run) == ["ben", "joe"]


# Emily works at the same time as Joe and Ben, and nothing connects the two.
_PARALLEL = _ONLY_END.replace(
    'sourceRef="draft" targetRef="check"/>',
    """sourceRef="draft" targetRef="split"/>
    <parallelGateway id="split"/>
    <sequenceFlow id="p1" sourceRef="split" targetRef="check"/>
    <sequenceFlow id="p2" sourceRef="split" targetRef="price"/>
    <userTask id="price" name="Price"><extensionElements>
      <pw:actor source="participant" ref="emily"/>
    </extensionElements></userTask>
    <sequenceFlow id="p3" sourceRef="price" targetRef="quote"/>
    <userTask id="quote" name="Quote"><extensionElements>
      <pw:actor source="participant" ref="emily"/>
    </extensionElements></userTask>
    <sequenceFlow id="p4" sourceRef="quote" targetRef="quoted"/>
    <endEvent id="quoted"/>""",
)


@pytest.mark.story("US-DES-04")
def test_undoing_a_revert_leaves_other_branches_alone(
    api: _Api,  # noqa: F811
    clock: Any,
) -> None:
    run = _started(api, _PARALLEL)
    run.do("emily", "price")
    run.back("jane", "price")
    clock(hours=5)
    # The engine has not looked yet when Jane undoes that.
    run.undo("jane")
    _sweep(run)
    assert run.state()["explain"] == "open"


@pytest.mark.story("US-DES-04")
def test_whoever_takes_over_reads_why_the_step_came_back(
    api: _Api,  # noqa: F811
    clock: Any,
) -> None:
    run = _started(api, _PROCESS)
    run.do("joe", "check")
    run.do("ben", "check")
    run.back("jane", "check")
    run.do("joe", "check")
    # Joe has worked since, so Jane cannot undo it any more.
    assert run.undo("jane", 409)["type"] == problem_type("work_since_revert")
    clock(hours=4)
    _sweep(run)
    (task,) = run.client("emily", "GET", "tasks")["items"]
    assert (task["returned"]["reason"], task["handed_over"]) == ("Wrong sum", True)
    (revert,) = run.seen("emily")["reverts"]
    assert revert["reason"] == "Wrong sum"
    # His work is lost to the handover, and it still counts.
    assert run.undo("jane", 409)["type"] == problem_type("work_since_revert")


@pytest.mark.story("US-DES-04")
def test_a_lost_step_opens_the_run_to_nobody_new(
    api: _Api,  # noqa: F811
    clock: Any,
) -> None:
    """Someone who joins the group after it lost the step has no part in the run."""
    desk = """<pw:participant name="desk">
          <pw:member person="joe"/><pw:member person="ben"/>
        </pw:participant>"""
    group = '<pw:participant name="desk" group="Finance"/>'
    assert desk in _PROCESS
    run = _started(api, _PROCESS.replace(desk, group))
    clock(hours=4)
    _sweep(run)
    with Session(api.engine) as db, db.begin():
        finance = db.exec(select(Group).where(Group.name == "Finance")).one()
        db.add(
            GroupMembership(
                user_id=api.users["joe"].id, group_id=finance.id, source=Source.local
            )
        )
    run.client("joe", "GET", f"runs/{run.id}", 404)
    # Ben had the step, so he still sees the run. His task promises nothing.
    assert run.client("ben", "GET", f"runs/{run.id}")["status"] == "running"
    with Session(api.engine) as db:
        lost = db.exec(
            select(Task.id).where(Task.actor_id == api.users["ben"].id)
        ).one()
    assert run.client("ben", "GET", f"tasks/{lost}")["next_escalation"] is None


@pytest.mark.story("US-DES-04")
def test_a_run_that_someone_changes_waits_for_the_next_look(
    api: _Api,  # noqa: F811
    clock: Any,
) -> None:
    run = _started(api, _PROCESS)
    clock(hours=4)
    with Session(api.engine) as other, other.begin():
        other.exec(select(Run).with_for_update()).all()
        _sweep(run)
    assert _waiting(run) == ["ben", "joe"]
    # A server that stops does not start anything new.
    escalation.sweep(api.engine, kickoff.NOW, stopping=lambda: True)
    assert _waiting(run) == ["ben", "joe"]
    _sweep(run)
    assert _waiting(run) == ["emily"]
