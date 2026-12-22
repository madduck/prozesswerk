"""Golden run: finance approval with named people and a lead (US-RUN-19, US-RUN-20).

The process is in examples/finance-approval/bundle. The scenario and its expected trace
are here, in one place. Run `pytest --inline-snapshot=review` to see proposed changes, and
`--inline-snapshot=fix` to accept an intended change into this file.
"""

import pytest
from inline_snapshot import snapshot

from .conftest import _USERS


@pytest.mark.story("US-RUN-19")
@pytest.mark.story("US-RUN-20")
def test_finance_approval_names_people_and_the_lead_submits(process) -> None:
    run = process.deploy("finance-approval", groups={"Finance": ["ben", "mary", "joe"]})

    run.start(by="ben", at="09:00")
    run.task("name_people").act(
        by="ben",
        at="09:10",
        choice="count",
        people=[str(_USERS["ben"]), str(_USERS["mary"])],
        lead=str(_USERS["mary"]),
    )
    run.task("submit_link").act(
        by="mary", at="10:00", choice="count", url="https://example.org/doc"
    )

    assert run.status == "completed"
    assert run.trace() == snapshot(
        [
            {"at": "09:00", "type": "RunStarted", "actor": "ben"},
            {
                "at": "09:00",
                "type": "StepActivated",
                "step": "name_people",
                "actors": ["ben"],
            },
            {
                "at": "09:00",
                "type": "TaskCreated",
                "step": "name_people",
                "actor": "ben",
            },
            {
                "at": "09:10",
                "type": "TaskSubmitted",
                "step": "name_people",
                "actor": "ben",
                "choice": "count",
                "has_data": True,
            },
            {
                "at": "09:10",
                "type": "ActivationClosed",
                "step": "name_people",
                "reason": "completion",
                "outcome": "ok",
            },
            {"at": "09:10", "type": "StepCompleted", "step": "name_people"},
            {
                "at": "09:10",
                "type": "StepActivated",
                "step": "submit_link",
                "actors": ["mary"],
            },
            {
                "at": "09:10",
                "type": "TaskCreated",
                "step": "submit_link",
                "actor": "mary",
            },
            {
                "at": "10:00",
                "type": "TaskSubmitted",
                "step": "submit_link",
                "actor": "mary",
                "choice": "count",
                "has_data": True,
            },
            {
                "at": "10:00",
                "type": "ActivationClosed",
                "step": "submit_link",
                "reason": "completion",
                "outcome": "ok",
            },
            {"at": "10:00", "type": "StepCompleted", "step": "submit_link"},
            {"at": "10:00", "type": "RunCompleted"},
        ]
    )
    assert run.state() == snapshot(
        {
            "activations": [
                {"step": "name_people", "close_reason": "completion", "outcome": "ok"},
                {"step": "submit_link", "close_reason": "completion", "outcome": "ok"},
            ],
            "tasks": [
                {
                    "step": "name_people",
                    "actor": "ben",
                    "status": "submitted",
                    "choice": "count",
                },
                {
                    "step": "submit_link",
                    "actor": "mary",
                    "status": "submitted",
                    "choice": "count",
                },
            ],
        }
    )
