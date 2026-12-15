"""Structural graph checks run before any process instance can exist."""

from pathlib import Path

import pytest

from prozesswerk.processes.bpmn import BPMN, DefinitionError, parse_bpmn
from prozesswerk.processes.graph import validate_graph

from .test_spiffworkflow import COMBINED, EXCLUSIVE


def _graph(body: str) -> bytes:
    return f'''<definitions xmlns="{BPMN}"><process id="demo">
<startEvent id="start"/>
{body}
<endEvent id="end"/>
</process></definitions>'''.encode()


def _flow(source: str, target: str, name: str = "f") -> str:
    return f'<sequenceFlow id="{name}" sourceRef="{source}" targetRef="{target}"/>'


def test_spike_graphs_pass_topology_only() -> None:
    for data in (
        EXCLUSIVE,
        COMBINED,
        Path("examples/team-signoff/bundle/process.bpmn").read_bytes(),
    ):
        validate_graph(parse_bpmn(data))


def test_multiple_ends_and_boundary_timer() -> None:
    body = (
        '<userTask id="review"/>'
        + _flow("start", "review")
        + _flow("review", "end", "done")
    )
    body += '<boundaryEvent id="timeout" attachedToRef="review"><timerEventDefinition><timeDuration>PT1H</timeDuration></timerEventDefinition></boundaryEvent>'
    body += '<endEvent id="late"/>' + _flow("timeout", "late", "expired")
    validate_graph(parse_bpmn(_graph(body)))


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ("<userTask/>", "missing_id"),
        ('<userTask id="start"/>', "duplicate_id"),
        ('<startEvent id="other"/>', "start_count"),
        (_flow("start", "missing"), "unknown_node"),
        (_flow("missing", "end"), "unknown_node"),
        (_flow("start", "f"), "unknown_node"),
        (_flow("end", "start"), "invalid_flow"),
        (_flow("start", "start"), "invalid_flow"),
        (_flow("start", "end") + '<userTask id="orphan"/>', "unreachable_node"),
        (
            '<userTask id="review"/>'
            + _flow("start", "review")
            + _flow("start", "end", "ok"),
            "dead_end",
        ),
        (
            '<userTask id="a"/><userTask id="b"/>'
            + _flow("start", "a")
            + _flow("a", "b", "ab")
            + _flow("b", "a", "ba")
            + _flow("b", "end", "exit"),
            "cycle",
        ),
        (
            '<exclusiveGateway id="g"/>'
            + _flow("start", "g")
            + _flow("g", "end", "yes")
            + _flow("g", "end", "no"),
            "missing_default",
        ),
        (
            '<exclusiveGateway id="g" default="f"/>'
            + _flow("start", "g")
            + _flow("g", "end", "yes")
            + _flow("g", "end", "no"),
            "invalid_default",
        ),
        (
            '<boundaryEvent id="b" attachedToRef="start"><timerEventDefinition/></boundaryEvent>',
            "invalid_boundary",
        ),
        (
            '<userTask id="task"/><boundaryEvent id="b" attachedToRef="task"/>',
            "invalid_boundary",
        ),
        (
            '<userTask id="task"/><boundaryEvent id="b" attachedToRef="task"><timerEventDefinition/></boundaryEvent>'
            + _flow("start", "b"),
            "invalid_flow",
        ),
    ],
)
def test_invalid_graph(body: str, code: str) -> None:
    with pytest.raises(DefinitionError, match=code) as exc:
        validate_graph(parse_bpmn(_graph(body)))
    assert exc.value.line >= 1 and exc.value.element


def test_missing_end() -> None:
    with pytest.raises(DefinitionError, match="end_required"):
        validate_graph(parse_bpmn(_graph("").replace(b'<endEvent id="end"/>', b"")))
