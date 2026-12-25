"""Golden run: the starter picks the person responsible in the start form (US-RUN-22).

The process is in examples/assign-work/bundle. Run `pytest --inline-snapshot=review` to
see proposed changes, and `--inline-snapshot=fix` to accept an intended change.
"""

from typing import Any

import pytest
from inline_snapshot import snapshot

from .conftest import _USERS


@pytest.mark.story("US-RUN-22")
def test_the_person_picked_at_start_does_the_first_step(process: Any) -> None:
    """Ben picks Mary when he starts the run, so the only task goes to her."""
    run = process.deploy("assign-work", groups={"Technical Board": ["ben", "mary"]})

    run.start(by="ben", at="09:00", responsible=[str(_USERS["mary"])], note="Draft it")
    run.task("do_work").act(by="mary", at="10:00", choice="count")

    assert run.status == "completed"
    assert run.trace() == snapshot(
        [
            {"at": "09:00", "type": "RunStarted", "actor": "ben"},
            {
                "at": "09:00",
                "type": "StepActivated",
                "step": "do_work",
                "actors": ["mary"],
            },
            {"at": "09:00", "type": "TaskCreated", "step": "do_work", "actor": "mary"},
            {
                "at": "10:00",
                "type": "TaskSubmitted",
                "step": "do_work",
                "actor": "mary",
                "choice": "count",
                "has_data": False,
            },
            {
                "at": "10:00",
                "type": "ActivationClosed",
                "step": "do_work",
                "reason": "completion",
                "outcome": "ok",
            },
            {"at": "10:00", "type": "StepCompleted", "step": "do_work"},
            {"at": "10:00", "type": "RunCompleted"},
        ]
    )
    assert run.state() == snapshot(
        {
            "activations": [
                {"step": "do_work", "close_reason": "completion", "outcome": "ok"}
            ],
            "tasks": [
                {
                    "step": "do_work",
                    "actor": "mary",
                    "status": "submitted",
                    "choice": "count",
                }
            ],
        }
    )
