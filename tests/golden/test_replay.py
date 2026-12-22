"""Compare a detached event stream with the production checklist state."""

from copy import deepcopy
from typing import Any
from uuid import uuid4

from sqlmodel import Session, col, select

from prozesswerk.db.definitions import DefinitionAsset
from prozesswerk.db.runs import Activation, Event, Run, RunParticipant, Task
from prozesswerk.processes.verification import compare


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
        named = db.exec(select(RunParticipant)).all()

    def check(history: list[Event]) -> list[str]:
        return compare(xml, 1, history, run, activations, tasks, named)

    assert check(events) == []
    tampered = deepcopy(events)
    submitted = next(event for event in tampered if event.type == "TaskSubmitted")
    submitted.payload = {**submitted.payload, "schema_version": 2, "named": []}
    assert check(tampered) == ["events"]
    stray = RunParticipant(run_id=run.id, user_id=uuid4(), first_seq=1)
    assert compare(xml, 1, events, run, activations, tasks, [stray]) == ["participants"]
    assert check(events[:-1]) == ["events"]
    assert check(events + [events[-1]]) == ["events"]
    assert check(events[1:]) == ["events"]
    for index, key, value in [
        (0, "version", 2),
        (1, "actors", []),
        (2, "step", "other"),
        (3, "submitted_by", "other"),
        (4, "step", "other"),
        (5, "successors", []),
        (5, "output", {}),
    ]:
        changed = deepcopy(events)
        changed[index].payload[key] = value
        assert check(changed) == ["events"], key
    events[1].payload["completion_result"] = 2
    assert check(events) == ["activations", "completion"]
