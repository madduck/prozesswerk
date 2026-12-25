"""Golden run: work goes back after a join, and a completed run reopens (US-RUN-08)."""

import pytest
from inline_snapshot import snapshot


@pytest.mark.story("US-RUN-08")
@pytest.mark.story("US-RUN-27")
def test_team_signoff_goes_back_and_reopens(process) -> None:
    run = process.deploy("team-signoff", groups={"Finance": ["mary", "ben"]})
    run.start(by="jane", at="09:00")
    run.task("draft").act(by="jane", at="09:10", choice="count", summary="Draft")
    run.task("signoff").act(by="mary", at="10:00", choice="count")
    run.task("joe_task").act(by="joe", at="11:00", choice="count")
    run.task("alice_task").act(by="alice", at="11:05", choice="count")
    before = len(run.trace())

    # Emily finds a mistake in Joe's part. Alice's stands.
    run.send_back("joe_task", by="emily", at="11:30", reason="Figures are wrong")
    run.task("joe_task").act(by="joe", at="11:40", choice="count")
    run.task("finalise").act(by="emily", at="12:00", choice="count", deliverable="Done")
    assert run.status == "completed"

    # Jane reopens the finished run by mistake, and takes that back.
    run.send_back("draft", by="jane", at="13:00", reason="New figures")
    assert run.status == "running"
    run.undo(by="jane", at="13:01")
    assert run.status == "completed"

    assert run.trace()[before:] == snapshot(
        [
            {
                "at": "11:30",
                "type": "RunReverted",
                "actor": "emily",
                "target": "joe_task",
                "undone": ["finalise"],
                "was_completed": False,
            },
            {
                "at": "11:30",
                "type": "StepActivated",
                "step": "joe_task",
                "actors": ["joe"],
            },
            {"at": "11:30", "type": "TaskCreated", "step": "joe_task", "actor": "joe"},
            {
                "at": "11:40",
                "type": "TaskSubmitted",
                "step": "joe_task",
                "actor": "joe",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "11:40",
                "type": "ActivationClosed",
                "step": "joe_task",
                "reason": "completion",
                "outcome": "ok",
            },
            {"at": "11:40", "type": "StepCompleted", "step": "joe_task"},
            {
                "at": "11:40",
                "type": "StepActivated",
                "step": "finalise",
                "actors": ["emily"],
            },
            {
                "at": "11:40",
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
            {
                "at": "13:00",
                "type": "RunReverted",
                "actor": "jane",
                "target": "draft",
                "undone": ["signoff", "joe_task", "alice_task", "finalise"],
                "was_completed": True,
            },
            {
                "at": "13:00",
                "type": "StepActivated",
                "step": "draft",
                "actors": ["jane"],
            },
            {"at": "13:00", "type": "TaskCreated", "step": "draft", "actor": "jane"},
            {"at": "13:01", "type": "RevertUndone", "actor": "jane", "discarded": []},
            {"at": "13:01", "type": "RunCompleted"},
        ]
    )
