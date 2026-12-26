"""Golden run: a blocked vote sends the work back, and the next one passes (US-RUN-28)."""

import pytest
from inline_snapshot import snapshot


@pytest.mark.story("US-RUN-28")
def test_a_blocked_proposal_is_revised_and_published(process) -> None:
    run = process.deploy("proposal-review", groups={"Panel": ["mary", "ben", "joe"]})
    run.start(by="mary", at="09:00")
    run.task("draft").act(by="mary", at="09:10", choice="count", proposal="First")
    before = len(run.trace())
    # Everyone may answer, also after a block.
    run.task("review").act(by="ben", at="10:00", choice="veto", reason="No total")
    run.task("review").act(by="mary", at="10:05", choice="count")
    run.task("review").act(by="joe", at="10:10", choice="count")

    run.task("draft").act(by="mary", at="11:00", choice="count", proposal="Second")
    for number, voter in enumerate(("ben", "joe", "mary")):
        run.task("review").act(by=voter, at=f"12:0{number}", choice="count")
    run.task("publish").act(by="mary", at="13:00", choice="count")
    assert run.status == "completed"
    assert run.trace()[before:] == snapshot(
        [
            {
                "at": "10:00",
                "type": "TaskSubmitted",
                "step": "review",
                "actor": "ben",
                "choice": "veto",
                "has_data": False,
            },
            {
                "at": "10:05",
                "type": "TaskSubmitted",
                "step": "review",
                "actor": "mary",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "10:10",
                "type": "TaskSubmitted",
                "step": "review",
                "actor": "joe",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "10:10",
                "type": "ActivationClosed",
                "step": "review",
                "reason": "answered",
                "outcome": "veto",
            },
            {"at": "10:10", "type": "StepCompleted", "step": "review"},
            {
                "at": "10:10",
                "type": "RunReverted",
                "target": "draft",
                "undone": ["review"],
                "was_completed": False,
                "blocked": "review",
            },
            {
                "at": "10:10",
                "type": "StepActivated",
                "step": "draft",
                "actors": ["mary"],
            },
            {"at": "10:10", "type": "TaskCreated", "step": "draft", "actor": "mary"},
            {
                "at": "11:00",
                "type": "TaskSubmitted",
                "step": "draft",
                "actor": "mary",
                "choice": "count",
                "has_data": True,
            },
            {
                "at": "11:00",
                "type": "ActivationClosed",
                "step": "draft",
                "reason": "completion",
                "outcome": "ok",
            },
            {"at": "11:00", "type": "StepCompleted", "step": "draft"},
            {
                "at": "11:00",
                "type": "StepActivated",
                "step": "review",
                "actors": ["mary", "ben", "joe"],
            },
            {"at": "11:00", "type": "TaskCreated", "step": "review", "actor": "mary"},
            {"at": "11:00", "type": "TaskCreated", "step": "review", "actor": "ben"},
            {"at": "11:00", "type": "TaskCreated", "step": "review", "actor": "joe"},
            {
                "at": "12:00",
                "type": "TaskSubmitted",
                "step": "review",
                "actor": "ben",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "12:01",
                "type": "TaskSubmitted",
                "step": "review",
                "actor": "joe",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "12:02",
                "type": "TaskSubmitted",
                "step": "review",
                "actor": "mary",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "12:02",
                "type": "ActivationClosed",
                "step": "review",
                "reason": "quorum",
                "outcome": "ok",
            },
            {"at": "12:02", "type": "StepCompleted", "step": "review"},
            {
                "at": "12:02",
                "type": "StepActivated",
                "step": "publish",
                "actors": ["mary"],
            },
            {"at": "12:02", "type": "TaskCreated", "step": "publish", "actor": "mary"},
            {
                "at": "13:00",
                "type": "TaskSubmitted",
                "step": "publish",
                "actor": "mary",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "13:00",
                "type": "ActivationClosed",
                "step": "publish",
                "reason": "completion",
                "outcome": "ok",
            },
            {"at": "13:00", "type": "StepCompleted", "step": "publish"},
            {"at": "13:00", "type": "RunCompleted"},
        ]
    )
