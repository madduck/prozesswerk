"""Compare a detached event stream with the production checklist state."""

from collections.abc import Mapping
from copy import deepcopy
from typing import Any
from uuid import uuid4

from sqlmodel import Session, col, select

from prozesswerk.db.definitions import DefinitionAsset
from prozesswerk.db.runs import Activation, Event, Run, RunAppointee, Task
from prozesswerk.processes.verification import compare

from .conftest import _USERS


def test_replay_diagnostics(process: Any) -> None:
    scenario = process.deploy("team-signoff", groups={"Finance": ["mary", "ben"]})
    scenario.start(by="jane", at="09:00")
    scenario.task("draft").act(by="jane", at="09:10", choice="count", summary="Draft")
    scenario.task("signoff").act(by="mary", at="10:00", choice="count")
    scenario.task("joe_task").act(by="joe", at="11:00", choice="count")
    scenario.task("alice_task").act(by="alice", at="11:05", choice="count")
    scenario.task("finalise").act(
        by="emily", at="12:00", choice="count", deliverable="Done"
    )
    with Session(scenario.connection) as db:
        run = db.get_one(Run, scenario.id)
        xml = db.get_one(DefinitionAsset, (run.definition_id, "process.bpmn")).content
        events = list(db.exec(select(Event).order_by(col(Event.seq))))
        activations = db.exec(select(Activation)).all()
        tasks = db.exec(select(Task)).all()
        named = db.exec(select(RunAppointee)).all()

    def check(history: list[Event]) -> list[str]:
        return compare(xml, 1, history, run, activations, tasks, named)

    assert check(events) == []
    tampered = deepcopy(events)
    submitted = next(event for event in tampered if event.type == "TaskSubmitted")
    submitted.payload = {**submitted.payload, "schema_version": 2, "named": []}
    assert check(tampered) == ["events"]
    stray = RunAppointee(run_id=run.id, user_id=uuid4(), first_seq=1)
    assert compare(xml, 1, events, run, activations, tasks, [stray]) == ["participants"]
    assert check(events[:-1]) == ["events"]
    assert check(events + [events[-1]]) == ["events"]
    assert check(events[1:]) == ["events"]
    for index, key, value in [
        (0, "version", 2),
        (1, "actors", []),
        (2, "step", "other"),
        (3, "submitted_by", "other"),
        (3, "step", "other"),
        (4, "step", "other"),
        (5, "successors", []),
        (5, "output", {}),
    ]:
        changed = deepcopy(events)
        changed[index].payload[key] = value
        assert check(changed) == ["events"], key
    events[1].payload["completion_result"] = 2
    assert check(events) == ["activations", "completion"]


def test_replay_of_an_open_vote(process: Any) -> None:
    """An open round replays with its activation open, and closes on the last count."""
    scenario = process.deploy(
        "finance-approval", groups={"Finance": ["ben", "mary", "joe"]}
    )
    scenario.start(by="ben", at="09:00")
    scenario.task("name_people").act(
        by="ben",
        at="09:10",
        choice="count",
        people=[str(_USERS["ben"]), str(_USERS["mary"])],
        lead=str(_USERS["mary"]),
    )
    scenario.task("submit_link").act(
        by="mary", at="10:00", choice="count", url="https://example.org/doc"
    )
    scenario.task("vote").act(by="mary", at="10:30", choice="count")
    assert _mismatches(scenario) == []
    scenario.task("vote").act(by="ben", at="11:00", choice="count")
    assert _mismatches(scenario) == []


def test_replay_finds_changed_results(process: Any) -> None:
    """A result, the way back and the end point follow from the definition."""
    scenario = process.deploy("proposal-review", groups={"Panel": ["mary", "ben"]})
    scenario.start(by="mary", at="09:00")
    scenario.task("draft").act(by="mary", at="09:10", choice="count", proposal="A")
    scenario.task("review").act(by="ben", at="10:00", choice="veto", reason="No")
    scenario.task("review").act(by="mary", at="10:05", choice="count")
    scenario.task("draft").act(by="mary", at="11:00", choice="count", proposal="B")
    scenario.task("review").act(by="ben", at="12:00", choice="count")
    scenario.task("review").act(by="mary", at="12:05", choice="count")
    scenario.task("publish").act(by="mary", at="13:00", choice="count")
    assert _mismatches(scenario) == []
    kinds = [event["type"] for event in scenario.trace()]
    blocked = len(kinds) - 1 - kinds[::-1].index("RunReverted")
    for index, change in (
        (blocked - 2, {"outcome": "ok"}),
        (blocked, {"undone": []}),
        (blocked, {"blocked": None}),
        (len(kinds) - 1, {"ends": []}),
    ):
        assert _mismatches(scenario, {index: change}) == ["events"], change


def test_replay_checks_who_closed_a_vote(process: Any) -> None:
    """Only a person recorded when the vote opened can close it."""
    groups = {"Committee": ["mary", "ben"], "Chairs": ["alice"]}
    scenario = process.deploy("committee-decision", groups=groups)
    scenario.start(by="mary", at="09:00")
    scenario.task("propose").act(by="mary", at="09:10", choice="count", motion="A")
    opened = len(scenario.trace()) - 3
    scenario.task("decide").act(by="ben", at="10:00", choice="note")
    scenario.close("decide", by="alice", at="11:00")
    assert _mismatches(scenario) == []
    assert _mismatches(scenario, {opened: {"closers": None}}) == ["events"]
    other = {"closers": [str(_USERS["ben"])]}
    assert _mismatches(scenario, {opened: other}) == ["events"]


def _mismatches(
    scenario: Any, changes: Mapping[int, Mapping[str, object]] | None = None
) -> list[str]:
    """Compare the stored projection with the events, after any changes to them."""
    with Session(scenario.connection) as db:
        run = db.get_one(Run, scenario.id)
        xml = db.get_one(DefinitionAsset, (run.definition_id, "process.bpmn")).content
        events = list(db.exec(select(Event).order_by(col(Event.seq))))
        activations = db.exec(select(Activation)).all()
        tasks = db.exec(select(Task)).all()
        named = db.exec(select(RunAppointee)).all()
    events = deepcopy(events)
    for index, change in (changes or {}).items():
        events[index].payload.update(change)
    return compare(xml, 1, events, run, activations, tasks, named)
