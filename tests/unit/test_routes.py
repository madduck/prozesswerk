"""Paths that depend on how a step ends (ADR-0127)."""

import pytest

from prozesswerk.processes.bpmn import DefinitionError, parse_bpmn
from prozesswerk.processes.checklist import check_bundle
from prozesswerk.processes.director import replay
from prozesswerk.processes.graph import next_steps, steps_after, steps_in_order
from prozesswerk.processes.routes import routes

from .test_checklist import _archive

_PICK = (
    '<pw:form>{"type": "object", "required": ["who"], "properties": {"who": '
    '{"type": "array", "maxItems": 3, "items": {"type": "string", "maxLength": 36},'
    ' "x-pw-people": "finance"}}}</pw:form>'
)


def _step(key: str, extra: str = "", actor: str = 'source="starter"') -> str:
    return (
        f'<userTask id="{key}"><extensionElements><pw:actor {actor}/>{extra}'
        "</extensionElements></userTask>"
    )


def _vote(key: str, extra: str = "") -> str:
    """Return a step that can be blocked, and the gateway after it."""
    return (
        _step(key, f'<pw:quorum expr="all"/><pw:veto/>{extra}')
        + f'<exclusiveGateway id="after_{key}"/>'
        + f'<sequenceFlow id="to_{key}" sourceRef="{key}" targetRef="after_{key}"/>'
    )


def _xml(steps: str, *flows: str) -> str:
    """Write flows as `source target`, with an outcome as a third word."""
    drawn = ""
    for number, flow in enumerate(flows):
        source, target, *outcome = flow.split()
        extra = f' pw:outcome="{outcome[0]}"' if outcome else ""
        drawn += (
            f'<sequenceFlow id="f{number}" sourceRef="{source}" '
            f'targetRef="{target}"{extra}/>'
        )
    rejected = '<endEvent id="rejected"/>' if "rejected" in drawn else ""
    return f"""<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
      xmlns:pw="https://prozesswerk.example/ns">
  <process id="votes" isExecutable="true">
    <extensionElements>
      <pw:participants><pw:participant name="finance" group="Finance"/></pw:participants>
      <pw:startRule kind="group" ref="finance"/>
    </extensionElements>
    <startEvent id="start"/>{steps}{drawn}<endEvent id="end"/>{rejected}
  </process>
</definitions>"""


_FORWARD = _xml(
    _step("draft")
    + _vote("vote")
    + _step("revise")
    + '<exclusiveGateway id="merge"/>'
    + _step("publish"),
    "start draft",
    "draft vote",
    "after_vote merge ok",
    "after_vote revise veto",
    "revise merge",
    "merge publish",
    "publish end",
)


@pytest.mark.story("US-DES-13")
def test_paths_part_and_meet_again() -> None:
    check_bundle(_archive(_FORWARD))
    xml = _FORWARD.encode()
    document = parse_bpmn(xml)
    ways = sorted(sorted(way.opened) for way in routes(document))
    assert ways == [
        ["draft", "publish", "revise", "vote"],
        ["draft", "publish", "vote"],
    ]
    history = [("draft", "ok"), ("vote", "ok")]
    assert replay(xml, history).ready == ("publish",)
    history[1] = ("vote", "veto")
    assert replay(xml, history).ready == ("revise",)
    history += [("revise", "ok"), ("publish", "ok")]
    assert replay(xml, history).ends == ("end",)


@pytest.mark.story("US-DES-13")
def test_an_arrow_back_is_not_a_circle() -> None:
    """Both votes send the run back, the second one from a path of the first."""
    source = _xml(
        _step("draft") + _vote("first") + _vote("second") + _step("fix"),
        "start draft",
        "draft first",
        "after_first end ok",
        "after_first fix veto",
        "fix second",
        "after_second end ok",
        "after_second draft veto",
    )
    check_bundle(_archive(source))
    document = parse_bpmn(source.encode())
    order = [step.attrib["id"] for step in steps_in_order(document)]
    assert order == ["draft", "first", "fix", "second"]
    assert next_steps(document, "second") == set()
    assert steps_after(document, "draft") == {"first", "fix", "second"}
    ways = routes(document)
    assert [way.back for way in ways if way.back] == [("second", "draft")]


@pytest.mark.story("US-DES-13")
def test_a_branch_can_be_redone_after_a_join() -> None:
    """Whatever branch a run takes first, both are done before the vote."""
    source = _xml(
        '<parallelGateway id="fork"/><parallelGateway id="join"/>'
        + _step("a")
        + _step("b")
        + _vote("vote"),
        "start fork",
        "fork a",
        "fork b",
        "a join",
        "b join",
        "join vote",
        "after_vote end ok",
        "after_vote b veto",
    )
    check_bundle(_archive(source))


_PLAIN = ("start draft", "draft vote", "after_vote end ok")


@pytest.mark.story("US-DES-13")
@pytest.mark.parametrize(
    ("steps", "flows", "code", "element"),
    [
        # Every outcome needs one path.
        (_vote("vote"), _PLAIN, "unrouted_outcome", "vote"),
        (
            _vote("vote"),
            (*_PLAIN, "after_vote rejected veto", "after_vote draft veto"),
            "unrouted_outcome",
            "vote",
        ),
        (
            _vote("vote"),
            (*_PLAIN, "after_vote rejected expired"),
            "unrouted_outcome",
            "vote",
        ),
        (
            _step("vote", '<pw:quorum expr="one"/><pw:veto/>'),
            ("start draft", "draft vote", "vote end"),
            "unrouted_outcome",
            "vote",
        ),
        # Both paths leave the step itself, one of them backwards.
        (
            _step("vote", '<pw:quorum expr="one"/><pw:veto/>'),
            ("start draft", "draft vote", "vote end ok", "vote draft veto"),
            "unrouted_outcome",
            "vote",
        ),
        # Only a vote can be blocked.
        (
            _step("vote", "<pw:veto/>"),
            ("start draft", "draft vote", "vote end"),
            "invalid_veto",
            "vote",
        ),
        # Only a gateway right after such a step may name outcomes.
        (
            _step("vote"),
            ("start draft", "draft vote", "vote end ok"),
            "invalid_outcome",
            "f2",
        ),
        (
            _step("vote") + '<exclusiveGateway id="g"/>',
            ("start draft", "draft vote", "vote g", "g end ok", "g rejected veto"),
            "invalid_outcome",
            "f3",
        ),
        # The join waits for a branch that a block does not take.
        (
            '<parallelGateway id="fork"/><parallelGateway id="join"/>'
            + _step("other")
            + _vote("vote"),
            (
                "start draft",
                "draft fork",
                "fork other",
                "fork vote",
                "other join",
                "after_vote join ok",
                "after_vote rejected veto",
                "join end",
            ),
            "stuck_join",
            "join",
        ),
        # Both branches would reach the merge.
        (
            '<parallelGateway id="fork"/><exclusiveGateway id="merge"/>'
            + _step("a")
            + _step("b"),
            (
                "start draft",
                "draft fork",
                "fork a",
                "fork b",
                "a merge",
                "b merge",
                "merge end",
            ),
            "repeated_step",
            "merge",
        ),
        # The way back must lead to a step.
        (
            '<parallelGateway id="before"/>' + _vote("vote"),
            (
                "start draft",
                "draft before",
                "before vote",
                "after_vote end ok",
                "after_vote before veto",
            ),
            "invalid_return",
            "f4",
        ),
        # An approval never leads back.
        (
            _vote("vote"),
            ("start draft", "draft vote", "after_vote draft ok", "after_vote end veto"),
            "cycle",
            None,
        ),
    ],
)
def test_refused_paths(
    steps: str, flows: tuple[str, ...], code: str, element: str | None
) -> None:
    with pytest.raises(DefinitionError, match=code) as error:
        check_bundle(_archive(_xml(_step("draft") + steps, *flows)))
    assert element in (None, error.value.element_id)


@pytest.mark.story("US-DES-13")
def test_the_way_back_leads_to_a_step_that_was_done() -> None:
    """The run may have skipped `fix`, so nothing can send it back there."""
    source = _xml(
        _vote("first")
        + _step("fix")
        + '<exclusiveGateway id="merge"/>'
        + _vote("second"),
        "start first",
        "after_first merge ok",
        "after_first fix veto",
        "fix merge",
        "merge second",
        "after_second end ok",
        "after_second fix veto",
    )
    with pytest.raises(DefinitionError, match="invalid_return") as error:
        check_bundle(_archive(source))
    assert error.value.element_id == "f6"


@pytest.mark.story("US-DES-13")
def test_a_step_takes_people_only_from_a_form_that_is_always_filled_in() -> None:
    chosen = 'source="field" step="{}" field="who"'

    def process(source: str) -> bytes:
        return _archive(
            _xml(
                _step("draft", _PICK)
                + _vote("vote", _PICK)
                + _step("fix", _PICK)
                + '<exclusiveGateway id="merge"/>'
                + _step("publish", actor=chosen.format(source)),
                "start draft",
                "draft vote",
                "after_vote merge ok",
                "after_vote fix veto",
                "fix merge",
                "merge publish",
                "publish end",
            )
        )

    check_bundle(process("draft"))
    # A blocked vote has no answers, and a skipped step neither.
    for source in ("vote", "fix"):
        with pytest.raises(DefinitionError, match="invalid_actor"):
            check_bundle(process(source))


@pytest.mark.story("US-DES-13")
def test_too_many_independent_votes_are_refused() -> None:
    names = [f"v{number}" for number in range(9)]
    flows = [f"start {names[0]}"]
    gateways = ""
    for name, following in zip(names, [*names[1:], "end"], strict=True):
        gateways += f'<exclusiveGateway id="m_{name}"/>'
        flows += [
            f"after_{name} m_{name} ok",
            f"after_{name} m_{name} veto",
            f"m_{name} {following}",
        ]
    with pytest.raises(DefinitionError, match="too_many_routes"):
        check_bundle(_archive(_xml("".join(map(_vote, names)) + gateways, *flows)))
