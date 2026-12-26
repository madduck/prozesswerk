"""Replay ordinary work from pinned BPMN and completed step IDs."""

from pathlib import Path

import pytest

from prozesswerk.processes.director import Progress, replay

TEAM = Path("examples/team-signoff/bundle/process.bpmn").read_bytes()


@pytest.mark.parametrize(
    ("first", "second"), [("joe_task", "alice_task"), ("alice_task", "joe_task")]
)
def test_replay_each_prefix(first: str, second: str) -> None:
    history = ("draft", "signoff", first, second, "finalise")
    expected = (
        Progress(("draft",), False),
        Progress(("signoff",), False),
        Progress(("alice_task", "joe_task"), False),
        Progress((second,), False),
        Progress(("finalise",), False),
        Progress((), True, ("end",)),
    )
    for count, progress in enumerate(expected):
        assert replay(TEAM, [(step, "ok") for step in history[:count]]) == progress


@pytest.mark.parametrize(
    "history",
    [
        ["unknown"],
        ["signoff"],
        ["draft", "draft"],
        ["draft", "signoff", "joe_task", "finalise"],
        ["draft", "signoff", "joe_task", "alice_task", "finalise", "draft"],
    ],
)
def test_reject_step_that_is_not_ready(history: list[str]) -> None:
    with pytest.raises(ValueError, match="step_not_ready"):
        replay(TEAM, [(step, "ok") for step in history])


def test_use_pinned_ids() -> None:
    xml = TEAM.replace(b'"draft"', b'"prepare"')
    assert replay(xml, []) == Progress(("prepare",), False)


@pytest.mark.parametrize(
    "xml",
    [
        TEAM.replace(b"userTask", b"serviceTask"),
        TEAM.replace(
            b'targetRef="draft"/>',
            b'targetRef="draft"><conditionExpression>true</conditionExpression></sequenceFlow>',
        ),
    ],
)
def test_reject_non_checklist_graph(xml: bytes) -> None:
    with pytest.raises(ValueError, match="unsupported_checklist_element"):
        replay(xml, [])
