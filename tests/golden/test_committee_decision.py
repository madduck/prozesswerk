"""Golden run: people abstain, and a chair closes the vote (US-RUN-10)."""

import pytest
from inline_snapshot import snapshot


@pytest.mark.story("US-RUN-06")
@pytest.mark.story("US-RUN-10")
def test_a_chair_closes_votes_with_and_without_a_majority(process) -> None:
    groups = {"Committee": ["mary", "ben", "joe"], "Chairs": ["alice"]}
    run = process.deploy("committee-decision", groups=groups)
    run.start(by="mary", at="09:00")
    run.task("propose").act(by="mary", at="09:10", choice="count", motion="Paint it")
    before = len(run.trace())
    run.task("decide").act(by="ben", at="10:00", choice="note", reason="Not there")
    run.task("decide").act(by="mary", at="10:05", choice="count")
    # The majority is reached, but the vote waits for the chair.
    run.task("decide").act(by="joe", at="10:10", choice="count")
    run.close("decide", by="alice", at="11:00")
    run.task("announce").act(by="mary", at="12:00", choice="count")
    assert run.status == "completed"
    assert run.trace()[before:] == snapshot(
        [
            {
                "at": "10:00",
                "type": "TaskSubmitted",
                "step": "decide",
                "actor": "ben",
                "choice": "note",
                "has_data": False,
            },
            {
                "at": "10:05",
                "type": "TaskSubmitted",
                "step": "decide",
                "actor": "mary",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "10:10",
                "type": "TaskSubmitted",
                "step": "decide",
                "actor": "joe",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "11:00",
                "type": "ActivationClosed",
                "step": "decide",
                "actor": "alice",
                "reason": "manual_close",
                "outcome": "ok",
            },
            {"at": "11:00", "type": "StepCompleted", "step": "decide"},
            {
                "at": "11:00",
                "type": "StepActivated",
                "step": "announce",
                "actors": ["mary"],
            },
            {"at": "11:00", "type": "TaskCreated", "step": "announce", "actor": "mary"},
            {
                "at": "12:00",
                "type": "TaskSubmitted",
                "step": "announce",
                "actor": "mary",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "12:00",
                "type": "ActivationClosed",
                "step": "announce",
                "reason": "completion",
                "outcome": "ok",
            },
            {"at": "12:00", "type": "StepCompleted", "step": "announce"},
            {"at": "12:00", "type": "RunCompleted"},
        ]
    )

    # Done again, the chair closes it too early.
    run.send_back("decide", by="mary", at="13:00", reason="Wrong colour")
    before = len(run.trace())
    run.task("decide").act(by="mary", at="13:10", choice="count")
    run.close("decide", by="alice", at="13:20")
    assert run.status == "completed"
    assert run.trace()[before:] == snapshot(
        [
            {
                "at": "13:10",
                "type": "TaskSubmitted",
                "step": "decide",
                "actor": "mary",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "13:20",
                "type": "ActivationClosed",
                "step": "decide",
                "actor": "alice",
                "reason": "manual_close",
                "outcome": "expired",
            },
            {"at": "13:20", "type": "StepCompleted", "step": "decide"},
            {"at": "13:20", "type": "RunCompleted", "ends": ["rejected"]},
        ]
    )


@pytest.mark.story("US-RUN-10")
def test_a_due_date_closes_the_vote(process) -> None:
    """Silence neither blocks the vote nor approves it."""
    groups = {"Committee": ["mary", "ben", "joe"], "Chairs": ["alice"]}
    run = process.deploy("committee-decision", groups=groups)
    run.start(by="mary", at="09:00")
    run.task("propose").act(by="mary", at="09:10", choice="count", motion="Paint it")
    run.task("decide").act(by="mary", at="10:00", choice="count")
    run.task("decide").act(by="ben", at="11:00", choice="count")
    before = len(run.trace())
    assert run.wait(at="+7 09:09") == 0
    assert run.wait(at="+7 09:10") == 1
    assert run.trace()[before:] == snapshot(
        [
            {
                "at": "+7 09:10",
                "type": "EscalationFired",
                "step": "decide",
                "action": "end",
            },
            {
                "at": "+7 09:10",
                "type": "ActivationClosed",
                "step": "decide",
                "reason": "deadline",
                "outcome": "ok",
            },
            {"at": "+7 09:10", "type": "StepCompleted", "step": "decide"},
            {
                "at": "+7 09:10",
                "type": "StepActivated",
                "step": "announce",
                "actors": ["mary"],
            },
            {
                "at": "+7 09:10",
                "type": "TaskCreated",
                "step": "announce",
                "actor": "mary",
            },
        ]
    )

    # The time has passed when the vote opens again, so it waits for the chair.
    run.send_back("propose", by="mary", at="+7 10:00", reason="Another colour")
    run.task("propose").act(by="mary", at="+7 10:10", choice="count", motion="Red")
    assert run.wait(at="+30 09:00") == 0


@pytest.mark.story("US-RUN-10")
def test_a_due_date_ends_a_vote_with_too_few_approvals(process) -> None:
    groups = {"Committee": ["mary", "ben", "joe"], "Chairs": ["alice"]}
    run = process.deploy("committee-decision", groups=groups)
    run.start(by="mary", at="09:00")
    run.task("propose").act(by="mary", at="09:10", choice="count", motion="Paint it")
    run.task("decide").act(by="mary", at="10:00", choice="count")
    run.wait(at="+7 09:10")
    assert run.status == "completed"
    assert run.state() == snapshot(
        {
            "activations": [
                {"step": "propose", "close_reason": "completion", "outcome": "ok"},
                {"step": "decide", "close_reason": "deadline", "outcome": "expired"},
            ],
            "tasks": [
                {
                    "step": "propose",
                    "actor": "mary",
                    "status": "submitted",
                    "choice": "count",
                },
                {
                    "step": "decide",
                    "actor": "mary",
                    "status": "submitted",
                    "choice": "count",
                },
                {"step": "decide", "actor": "ben", "status": "cancelled"},
                {"step": "decide", "actor": "joe", "status": "cancelled"},
            ],
        }
    )
