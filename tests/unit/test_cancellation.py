"""Check cancellation rules and its replay without a database (ADR-0087)."""

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError

from prozesswerk.db.runs import Activation, Event, Run, Task
from prozesswerk.processes.verification import compare
from prozesswerk.schemas import CancelRun

XML = Path("examples/team-signoff/bundle/process.bpmn").read_bytes()
NOW = datetime(2026, 1, 1, tzinfo=UTC)
DEFINITION = UUID("00000000-0000-4000-8000-0000000000d1")
RUN = UUID("00000000-0000-4000-8000-0000000000a1")
STARTER = UUID("00000000-0000-4000-8000-0000000000b1")
ADMIN = UUID("00000000-0000-4000-8000-0000000000b2")
ACTIVATION = UUID("00000000-0000-4000-8000-0000000000c1")
TASK = UUID("00000000-0000-4000-8000-0000000000c2")
JANE = UUID("00000000-0000-4000-8000-0000000000c3")


def _event(seq: int, kind: str, actor: UUID | None, /, **payload: object) -> Event:
    return Event(
        run_id=RUN,
        seq=seq,
        type=kind,
        definition_id=DEFINITION,
        actor_id=actor,
        recorded_at=NOW,
        payload={"schema_version": 1, **payload},
    )


def _history(*extra: Event) -> list[Event]:
    """Return a run that started, opened the draft step and was cancelled."""
    return [
        _event(1, "RunStarted", STARTER, version=1),
        _event(
            2,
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
            3,
            "TaskCreated",
            STARTER,
            step="draft",
            activation_id=str(ACTIVATION),
            actor=str(JANE),
            task_id=str(TASK),
        ),
        _event(4, "RunCancelled", ADMIN, reason="Superseded"),
        *extra,
    ]


def _stored(
    status: str = "cancelled", task_status: str = "cancelled", head_seq: int = 4
) -> tuple[Run, list[Activation], list[Task]]:
    run = Run(
        id=RUN,
        definition_id=DEFINITION,
        starter_id=STARTER,
        status=status,
        head_seq=head_seq,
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
        status=task_status,
        created_seq=3,
        closed_seq=4,
    )
    return run, [activation], [task]


@pytest.mark.story("US-RUN-17")
@pytest.mark.parametrize("reason", ["Superseded", "  Ops  ", "x" * 1024])
def test_cancel_accepts_a_reason(reason: str) -> None:
    assert CancelRun(reason=reason).reason == reason


@pytest.mark.story("US-RUN-17")
@pytest.mark.parametrize("reason", ["", " \t\n", "x" * 1025, "Bad\x00reason"])
def test_cancel_refuses_an_invalid_reason(reason: str) -> None:
    with pytest.raises(ValidationError):
        CancelRun(reason=reason)


@pytest.mark.story("US-RUN-17")
def test_replay_reproduces_a_cancelled_run() -> None:
    run, activations, tasks = _stored()
    assert compare(XML, 1, _history(), run, activations, tasks, []) == []


@pytest.mark.story("US-RUN-17")
def test_replay_reports_a_task_still_waiting_after_cancel() -> None:
    run, activations, tasks = _stored(task_status="waiting")
    assert compare(XML, 1, _history(), run, activations, tasks, []) == ["tasks"]


@pytest.mark.story("US-RUN-17")
def test_replay_reports_a_run_not_marked_cancelled() -> None:
    run, activations, tasks = _stored(status="running")
    assert compare(XML, 1, _history(), run, activations, tasks, []) == ["run"]


@pytest.mark.story("US-RUN-17")
def test_replay_refuses_a_submission_after_cancel() -> None:
    late = _event(
        5,
        "TaskSubmitted",
        JANE,
        step="draft",
        activation_id=str(ACTIVATION),
        task_id=str(TASK),
        choice="count",
        data_ref=None,
        submitted_by=str(JANE),
        source="self",
    )
    run, activations, tasks = _stored()
    assert compare(XML, 1, _history(late), run, activations, tasks, []) == ["events"]


@pytest.mark.story("US-RUN-18")
def test_replay_reproduces_an_archived_run() -> None:
    archived = _event(5, "RunArchived", ADMIN)
    run, activations, tasks = _stored(status="archived", head_seq=5)
    assert compare(XML, 1, _history(archived), run, activations, tasks, []) == []


@pytest.mark.story("US-RUN-18")
def test_replay_refuses_archiving_a_run_that_was_not_cancelled() -> None:
    history = _history()[:3] + [_event(4, "RunArchived", ADMIN)]
    run, activations, tasks = _stored(status="running", task_status="waiting")
    assert compare(XML, 1, history, run, activations, tasks, []) == ["events"]


@pytest.mark.story("US-RUN-18")
def test_replay_refuses_an_event_after_archiving() -> None:
    history = _history(_event(5, "RunArchived", ADMIN), _event(6, "RunArchived", ADMIN))
    run, activations, tasks = _stored(status="archived", head_seq=6)
    assert compare(XML, 1, history, run, activations, tasks, []) == ["events"]


@pytest.mark.story("US-RUN-27")
@pytest.mark.parametrize(
    ("name", "fields"),
    [
        ("RevertUndone", {"reverted_seq": 2}),
        ("RunReverted", {"target": "unknown", "undone": []}),
        ("RunReverted", {"target": "draft", "undone": []}),
    ],
)
def test_replay_refuses_a_revert_that_cannot_have_happened(
    name: str, fields: dict[str, object]
) -> None:
    """Nothing was sent back yet, no such step exists, or the step is not done."""
    odd = _event(4, name, ADMIN, **fields)
    run, activations, tasks = _stored(status="running", task_status="waiting")
    history = [*_history()[:3], odd]
    assert compare(XML, 1, history, run, activations, tasks, []) == ["events"]
