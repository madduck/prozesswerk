"""Golden run: a step escalates to other people, and then ends (US-DES-04)."""

import pytest
from inline_snapshot import snapshot

_GROUPS = {"Staff": ["mary"], "Finance": ["ben", "joe"], "Management": ["alice"]}


@pytest.mark.story("US-DES-04")
def test_nobody_pays_in_time(process) -> None:
    run = process.deploy("expense-claim", groups=_GROUPS)
    run.start(by="mary", at="09:00")
    run.task("claim").act(by="mary", at="09:10", choice="count", expense="Train")
    before = len(run.trace())
    # Nothing happens while there is time.
    assert run.wait(at="+5 09:09") == 0
    assert len(run.trace()) == before
    assert run.wait(at="+5 09:10") == 1
    assert run.wait(at="+7 09:09") == 0
    assert run.wait(at="+7 09:10") == 1
    assert run.wait(at="+30 09:00") == 0
    run.task("remind").act(by="mary", at="+30 09:00", choice="count")
    assert run.status == "completed"
    assert run.trace()[before:] == snapshot(
        [
            {
                "at": "+5 09:10",
                "type": "EscalationFired",
                "step": "pay",
                "action": "assign",
            },
            {
                "at": "+5 09:10",
                "type": "StepActivated",
                "step": "pay",
                "actors": ["alice"],
            },
            {"at": "+5 09:10", "type": "TaskCreated", "step": "pay", "actor": "alice"},
            {
                "at": "+7 09:10",
                "type": "EscalationFired",
                "step": "pay",
                "action": "end",
            },
            {
                "at": "+7 09:10",
                "type": "ActivationClosed",
                "step": "pay",
                "reason": "deadline",
                "outcome": "expired",
            },
            {"at": "+7 09:10", "type": "StepCompleted", "step": "pay"},
            {
                "at": "+7 09:10",
                "type": "StepActivated",
                "step": "remind",
                "actors": ["mary"],
            },
            {
                "at": "+7 09:10",
                "type": "TaskCreated",
                "step": "remind",
                "actor": "mary",
            },
            {
                "at": "+30 09:00",
                "type": "TaskSubmitted",
                "step": "remind",
                "actor": "mary",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "+30 09:00",
                "type": "ActivationClosed",
                "step": "remind",
                "reason": "completion",
                "outcome": "ok",
            },
            {"at": "+30 09:00", "type": "StepCompleted", "step": "remind"},
            {"at": "+30 09:00", "type": "RunCompleted", "ends": ["unpaid"]},
        ]
    )


@pytest.mark.story("US-DES-04")
def test_the_next_people_pay(process) -> None:
    run = process.deploy("expense-claim", groups=_GROUPS)
    run.start(by="mary", at="09:00")
    run.task("claim").act(by="mary", at="09:10", choice="count", expense="Train")
    run.wait(at="+5 09:10")
    run.task("pay").act(by="alice", at="+6 09:00", choice="count")
    assert run.status == "completed"
    assert run.wait(at="+30 09:00") == 0
    assert run.state() == snapshot(
        {
            "activations": [
                {"step": "claim", "close_reason": "completion", "outcome": "ok"},
                {"step": "pay", "close_reason": None, "outcome": None},
                {"step": "pay", "close_reason": "completion", "outcome": "ok"},
            ],
            "tasks": [
                {
                    "step": "claim",
                    "actor": "mary",
                    "status": "submitted",
                    "choice": "count",
                },
                {"step": "pay", "actor": "ben", "status": "cancelled"},
                {"step": "pay", "actor": "joe", "status": "cancelled"},
                {
                    "step": "pay",
                    "actor": "alice",
                    "status": "submitted",
                    "choice": "count",
                },
            ],
        }
    )
