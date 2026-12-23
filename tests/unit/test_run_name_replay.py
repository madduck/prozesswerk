"""Replay accepts run renames without treating them as steps (ADR-0102)."""

import pytest

from prozesswerk.db.runs import Activation, Event, Run, Task
from prozesswerk.processes.verification import compare

from .test_cancellation import (
    ACTIVATION,
    ADMIN,
    DEFINITION,
    JANE,
    NOW,
    RUN,
    STARTER,
    TASK,
    XML,
    _event,
)


def _named_history(*renames: Event, name: str | None = "Q1") -> list[Event]:
    """A named run that is renamed once, opened, and cancelled at seq 5."""
    return [
        _event(1, "RunStarted", STARTER, version=1, name=name),
        _event(2, "RunRenamed", STARTER, name="Q1 final"),
        _event(
            3,
            "StepActivated",
            STARTER,
            step="draft",
            activation_id=str(ACTIVATION),
            actors=[str(JANE)],
            completion_expr="one",
            completion_result=1,
            parent_activation_id=None,
        ),
        _event(
            4,
            "TaskCreated",
            STARTER,
            step="draft",
            activation_id=str(ACTIVATION),
            actor=str(JANE),
            task_id=str(TASK),
        ),
        _event(5, "RunCancelled", ADMIN, reason="Superseded"),
        *renames,
    ]


def _stored(name: str = "Q1 final") -> tuple[Run, list[Activation], list[Task]]:
    run = Run(
        id=RUN,
        definition_id=DEFINITION,
        starter_id=STARTER,
        name=name,
        status="cancelled",
        head_seq=5,
        started_at=NOW,
    )
    activation = Activation(
        id=ACTIVATION,
        run_id=RUN,
        step_id="draft",
        participant="jane",
        status="open",
        completion_expr="one",
        completion_result=1,
        activated_at=NOW,
        caused_by_seq=1,
    )
    task = Task(
        id=TASK,
        activation_id=ACTIVATION,
        actor_id=JANE,
        status="cancelled",
        created_seq=4,
        closed_seq=5,
    )
    return run, [activation], [task]


@pytest.mark.story("US-RUN-21")
def test_replay_follows_a_rename_and_its_name() -> None:
    run, activations, tasks = _stored()
    assert compare(XML, 1, _named_history(), run, activations, tasks, []) == []


@pytest.mark.story("US-RUN-21")
def test_replay_reports_a_name_the_log_does_not_show() -> None:
    run, activations, tasks = _stored(name="Q1")
    assert compare(XML, 1, _named_history(), run, activations, tasks, []) == ["run"]


@pytest.mark.story("US-RUN-21")
def test_replay_accepts_a_rename_after_cancelling() -> None:
    history = _named_history(_event(6, "RunRenamed", ADMIN, name="Q1 archive"))
    run, activations, tasks = _stored(name="Q1 archive")
    run.head_seq = 6
    assert compare(XML, 1, history, run, activations, tasks, []) == []


@pytest.mark.story("US-RUN-21")
def test_replay_refuses_a_rename_out_of_sequence() -> None:
    run, activations, tasks = _stored()
    history = _named_history()
    history[1] = _event(7, "RunRenamed", STARTER, name="Q1 final")
    assert compare(XML, 1, history, run, activations, tasks, []) == ["events"]


@pytest.mark.story("US-RUN-21")
def test_replay_refuses_a_rename_with_an_unknown_schema() -> None:
    run, activations, tasks = _stored()
    history = _named_history()
    history[1] = Event(
        run_id=RUN,
        seq=2,
        type="RunRenamed",
        definition_id=DEFINITION,
        actor_id=STARTER,
        recorded_at=NOW,
        payload={"schema_version": 2, "name": "Q1 final"},
    )
    assert compare(XML, 1, history, run, activations, tasks, []) == ["events"]
