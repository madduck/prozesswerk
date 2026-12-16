"""Golden run: team sign-off (US-RUN-13).

The process is in examples/team-signoff/bundle. The scenario and its expected trace are
here, in one place. Run `pytest --inline-snapshot=review` to see proposed changes, and
`--inline-snapshot=fix` to accept an intended change into this file.
"""

import pytest
from inline_snapshot import snapshot


@pytest.mark.story("US-RUN-13")
@pytest.mark.skip(reason="US-RUN-13 awaits the process fixture and engine (ADR-0059)")
def test_team_signoff_runs_to_completion(process) -> None:
    run = process.deploy("team-signoff", groups={"Finance": ["mary", "ben"]})

    run.start(by="jane", at="09:00")
    run.task("draft").act(
        by="jane", at="09:10", choice="count", summary="Q4 budget draft"
    )
    run.task("signoff").act(
        by="mary", at="10:00", choice="count"
    )  # Ben's task is cancelled
    run.task("joe_task").act(by="joe", at="11:00", choice="count")
    run.task("alice_task").act(by="alice", at="11:05", choice="count")
    run.task("finalise").act(
        by="emily", at="12:00", choice="count", deliverable="Q4 budget, signed off"
    )

    assert run.status == "completed"
    assert run.trace() == snapshot(
        [
            {"at": "09:00", "type": "RunStarted", "actor": "jane"},
            {
                "at": "09:00",
                "type": "StepActivated",
                "step": "draft",
                "actors": ["jane"],
            },
            {"at": "09:00", "type": "TaskCreated", "step": "draft", "actor": "jane"},
            {
                "at": "09:10",
                "type": "TaskSubmitted",
                "step": "draft",
                "actor": "jane",
                "choice": "count",
                "has_data": True,
            },
            {
                "at": "09:10",
                "type": "ActivationClosed",
                "step": "draft",
                "reason": "completion",
                "outcome": "ok",
            },
            {"at": "09:10", "type": "StepCompleted", "step": "draft"},
            {
                "at": "09:10",
                "type": "StepActivated",
                "step": "signoff",
                "actors": ["mary", "ben"],
            },
            {"at": "09:10", "type": "TaskCreated", "step": "signoff", "actor": "mary"},
            {"at": "09:10", "type": "TaskCreated", "step": "signoff", "actor": "ben"},
            {
                "at": "10:00",
                "type": "TaskSubmitted",
                "step": "signoff",
                "actor": "mary",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "10:00",
                "type": "ActivationClosed",
                "step": "signoff",
                "reason": "completion",
                "outcome": "ok",
            },
            {"at": "10:00", "type": "StepCompleted", "step": "signoff"},
            {
                "at": "10:00",
                "type": "StepActivated",
                "step": "joe_task",
                "actors": ["joe"],
            },
            {
                "at": "10:00",
                "type": "StepActivated",
                "step": "alice_task",
                "actors": ["alice"],
            },
            {"at": "10:00", "type": "TaskCreated", "step": "joe_task", "actor": "joe"},
            {
                "at": "10:00",
                "type": "TaskCreated",
                "step": "alice_task",
                "actor": "alice",
            },
            {
                "at": "11:00",
                "type": "TaskSubmitted",
                "step": "joe_task",
                "actor": "joe",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "11:00",
                "type": "ActivationClosed",
                "step": "joe_task",
                "reason": "completion",
                "outcome": "ok",
            },
            {"at": "11:00", "type": "StepCompleted", "step": "joe_task"},
            {
                "at": "11:05",
                "type": "TaskSubmitted",
                "step": "alice_task",
                "actor": "alice",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "11:05",
                "type": "ActivationClosed",
                "step": "alice_task",
                "reason": "completion",
                "outcome": "ok",
            },
            {"at": "11:05", "type": "StepCompleted", "step": "alice_task"},
            {
                "at": "11:05",
                "type": "StepActivated",
                "step": "finalise",
                "actors": ["emily"],
            },
            {
                "at": "11:05",
                "type": "TaskCreated",
                "step": "finalise",
                "actor": "emily",
            },
            {
                "at": "12:00",
                "type": "TaskSubmitted",
                "step": "finalise",
                "actor": "emily",
                "choice": "count",
                "has_data": True,
            },
            {
                "at": "12:00",
                "type": "ActivationClosed",
                "step": "finalise",
                "reason": "completion",
                "outcome": "ok",
            },
            {"at": "12:00", "type": "StepCompleted", "step": "finalise"},
            {"at": "12:00", "type": "RunCompleted"},
        ]
    )

    assert run.state() == snapshot(
        {
            "activations": [
                {"step": "draft", "close_reason": "completion", "outcome": "ok"},
                {"step": "signoff", "close_reason": "completion", "outcome": "ok"},
                {"step": "joe_task", "close_reason": "completion", "outcome": "ok"},
                {"step": "alice_task", "close_reason": "completion", "outcome": "ok"},
                {"step": "finalise", "close_reason": "completion", "outcome": "ok"},
            ],
            "tasks": [
                {
                    "step": "draft",
                    "actor": "jane",
                    "status": "submitted",
                    "choice": "count",
                },
                {
                    "step": "signoff",
                    "actor": "mary",
                    "status": "submitted",
                    "choice": "count",
                },
                {"step": "signoff", "actor": "ben", "status": "cancelled"},
                {
                    "step": "joe_task",
                    "actor": "joe",
                    "status": "submitted",
                    "choice": "count",
                },
                {
                    "step": "alice_task",
                    "actor": "alice",
                    "status": "submitted",
                    "choice": "count",
                },
                {
                    "step": "finalise",
                    "actor": "emily",
                    "status": "submitted",
                    "choice": "count",
                },
            ],
        }
    )
