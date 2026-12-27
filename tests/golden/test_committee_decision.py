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
