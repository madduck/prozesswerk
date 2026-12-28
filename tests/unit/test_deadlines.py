"""When a step is due, from its boundary timer (ADR-0125)."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from prozesswerk.processes.bpmn import DefinitionError, outcomes
from prozesswerk.processes.checklist import check_bundle
from prozesswerk.processes.deadlines import Handover, due_at, handed_to, strategies
from prozesswerk.processes.forms import date_defaults

from .test_checklist import _archive

_XML = Path("examples/team-signoff/bundle/process.bpmn").read_text()


def _timer(
    time: str, step: str = "draft", event: str = 'cancelActivity="false"'
) -> str:
    return (
        f'<boundaryEvent id="due_{step}" attachedToRef="{step}" {event}>'
        f"<timerEventDefinition>{time}</timerEventDefinition></boundaryEvent>"
    )


def _bundle(extra: str, zone: str = "Europe/Berlin", xml: str = _XML) -> bytes:
    if zone:
        xml = xml.replace("<process ", f'<process pw:timeZone="{zone}" ')
    return _archive(xml.replace("</process>", extra + "</process>"))


def _due(time: str, at: datetime, zone: str = "Europe/Berlin") -> str | None:
    checked = check_bundle(_bundle(_timer(time), zone))
    due = due_at(checked.document, "draft", at)
    return due and due.isoformat()


@pytest.mark.story("US-DES-12")
@pytest.mark.parametrize(
    ("time", "expected"),
    [
        # The clocks go forward on 29 March, and the time of day stays.
        ("<timeDuration>P5D</timeDuration>", "2026-04-01T08:30:00+00:00"),
        ("<timeDuration>P1W</timeDuration>", "2026-04-03T08:30:00+00:00"),
        ("<timeDuration>PT120H</timeDuration>", "2026-04-01T09:30:00+00:00"),
        ("<timeDuration>P1DT2H30M</timeDuration>", "2026-03-28T12:00:00+00:00"),
        ("<timeDate>2026-04-28 10:30</timeDate>", "2026-04-28T08:30:00+00:00"),
        ("<timeDate>2026-02-28T10:30:00</timeDate>", "2026-02-28T09:30:00+00:00"),
        # The hour that happens twice counts the first time.
        ("<timeDate>2026-10-25 02:30</timeDate>", "2026-10-25T00:30:00+00:00"),
    ],
)
def test_due(time: str, expected: str) -> None:
    """Friday 27 March, 10:30 in Berlin."""
    assert _due(time, datetime(2026, 3, 27, 9, 30, tzinfo=UTC)) == expected


@pytest.mark.story("US-DES-12")
def test_exact_hours_need_no_zone() -> None:
    at = datetime(2026, 3, 27, 9, 30, tzinfo=UTC)
    due = _due("<timeDuration>PT36H</timeDuration>", at, zone="")
    assert due == "2026-03-28T21:30:00+00:00"
    checked = check_bundle(_bundle(""))
    assert due_at(checked.document, "draft", at) is None


@pytest.mark.story("US-DES-12")
def test_the_type_that_a_modeler_writes_is_accepted() -> None:
    typed = (
        '<timeDuration xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xsi:type="tFormalExpression">PT1H</timeDuration>'
    )
    at = datetime(2026, 3, 27, 9, 30, tzinfo=UTC)
    assert _due(typed, at) == "2026-03-27T10:30:00+00:00"


@pytest.mark.story("US-DES-12")
@pytest.mark.parametrize(
    ("extra", "code"),
    [
        *[
            (_timer(f"<timeDuration>{text}</timeDuration>"), "invalid_deadline")
            for text in ("", "P", "PT", "P0D", "P1M", "P1Y", "-P1D", "5 days", "P1.5D")
        ],
        *[
            (_timer(f"<timeDate>{text}</timeDate>"), "invalid_deadline")
            for text in (
                "2026-02-30 10:30",
                "2026-02-28",
                "tomorrow",
                "0026-02-28 10:30",
                "2026-02-28T10:30Z",
                # The clocks skip this hour.
                "2026-03-29 02:30",
            )
        ],
        (_timer(""), "invalid_deadline"),
        (
            _timer("<timeDuration>PT1H</timeDuration><timeDate>x</timeDate>"),
            "invalid_deadline",
        ),
        (
            _timer("<timeDuration>P1D</timeDuration>")
            + _timer("<timeDuration>P2D</timeDuration>").replace("due_", "too_"),
            "duplicate_deadline",
        ),
        # A timer that ends its step needs a path, and any other must not have one.
        (_timer("<timeDuration>P1D</timeDuration>", event=""), "invalid_escalation"),
        (
            _timer("<timeDuration>P1D</timeDuration>")
            + '<endEvent id="late"/>'
            + '<sequenceFlow id="fl" sourceRef="due_draft" targetRef="late"/>',
            "invalid_escalation",
        ),
    ],
)
def test_refused_timers(extra: str, code: str) -> None:
    with pytest.raises(DefinitionError, match=code) as error:
        check_bundle(_bundle(extra))
    assert error.value.element_id


@pytest.mark.story("US-DES-12")
@pytest.mark.parametrize(
    "time",
    ["<timeDuration>P5D</timeDuration>", "<timeDate>2026-04-28 10:30</timeDate>"],
)
def test_calendar_times_need_a_zone(time: str) -> None:
    with pytest.raises(DefinitionError, match="invalid_time_zone"):
        check_bundle(_bundle(_timer(time), zone=""))


@pytest.mark.story("US-DES-12")
def test_a_form_can_suggest_a_date_before_the_deadline() -> None:
    field = {
        "type": "string",
        "format": "date",
        "maxLength": 10,
        "x-pw-default-date": {"days_before_deadline": 2},
    }
    xml = _XML.replace('{"type": "string", "maxLength": 4096}', json.dumps(field), 1)
    timer = _timer("<timeDate>2026-05-01 00:30</timeDate>")
    checked = check_bundle(_bundle(timer, xml=xml))
    at = datetime(2026, 3, 27, 9, 30, tzinfo=UTC)
    due = due_at(checked.document, "draft", at)
    # Half past midnight on 1 May in Berlin is still April in UTC.
    assert date_defaults(checked.document, checked.forms["draft"], at, due) == {
        "summary": "2026-04-29"
    }
    for value in (-1, True, "2"):
        field["x-pw-default-date"] = {"days_before_deadline": value}
        broken = _XML.replace(
            '{"type": "string", "maxLength": 4096}', json.dumps(field), 1
        )
        with pytest.raises(DefinitionError, match="invalid_form"):
            check_bundle(_bundle(timer, xml=broken))


@pytest.mark.story("US-DES-12")
def test_an_unknown_zone_is_refused() -> None:
    with pytest.raises(DefinitionError, match="invalid_time_zone"):
        check_bundle(
            _bundle(_timer("<timeDuration>PT1H</timeDuration>"), zone="Mars/Base")
        )


_CLOCK = '<sequenceFlow id="fl" sourceRef="due_draft" targetRef="late"/>'
_LATE = '<endEvent id="late"/>' + _CLOCK


def _escalating(
    *assigns: str, step: str = "draft", event: str = 'cancelActivity="true"'
) -> str:
    strategies = "".join(f"<pw:assign {assign}/>" for assign in assigns)
    return _timer("<timeDuration>PT4H</timeDuration>", step, event).replace(
        "<timerEvent",
        f"<extensionElements><pw:escalation>{strategies}</pw:escalation>"
        "</extensionElements><timerEvent",
        1,
    )


@pytest.mark.story("US-DES-04")
def test_strategies() -> None:
    joe = 'source="participant" ref="joe" within="P2D"'
    starter = 'source="starter" within="PT3H"'
    checked = check_bundle(_bundle(_escalating(joe, starter) + _LATE))
    assert strategies(checked.document, "draft") == [
        Handover("participant", "joe", "P2D"),
        Handover("starter", None, "PT3H"),
        None,
    ]
    assert strategies(checked.document, "signoff") == []
    # Joe has a step of his own, so he is not only asked when others are late.
    assert handed_to(checked.document) == set()
    informing = _escalating(starter, event='cancelActivity="false"')
    checked = check_bundle(_bundle(informing, zone=""))
    assert strategies(checked.document, "draft") == [Handover("starter", None, "PT3H")]


@pytest.mark.story("US-DES-04")
@pytest.mark.parametrize(
    ("extra", "code"),
    [
        *[
            (_escalating(assign) + _LATE, "invalid_escalation")
            for assign in (
                'source="participant" ref="stranger" within="P2D"',
                'source="participant" within="P2D"',
                'source="starter" ref="joe" within="P2D"',
                'source="field" within="P2D"',
                'source="starter"',
                'within="P2D"',
            )
        ],
        (_escalating('source="starter" within="P0D"') + _LATE, "invalid_deadline"),
        (_escalating('source="starter" within="soon"') + _LATE, "invalid_deadline"),
        # The path from the clock must not name an outcome.
        (
            _escalating()
            + '<endEvent id="late"/>'
            + _CLOCK.replace("/>", ' pw:outcome="ok"/>'),
            "invalid_escalation",
        ),
    ],
)
def test_refused_strategies(extra: str, code: str) -> None:
    with pytest.raises(DefinitionError, match=code):
        check_bundle(_bundle(extra))


@pytest.mark.story("US-DES-04")
def test_a_handover_by_days_needs_a_zone() -> None:
    with pytest.raises(DefinitionError, match="invalid_time_zone"):
        check_bundle(
            _bundle(_escalating('source="starter" within="P1D"') + _LATE, zone="")
        )


@pytest.mark.story("US-DES-04")
def test_a_second_clock_is_refused() -> None:
    second = _escalating().replace('id="due_draft"', 'id="too"')
    path = '<sequenceFlow id="fm" sourceRef="too" targetRef="late"/>'
    with pytest.raises(DefinitionError, match="duplicate_deadline"):
        check_bundle(_bundle(_escalating() + _LATE + second + path))


@pytest.mark.story("US-DES-04")
def test_a_vote_can_only_close() -> None:
    """It has paths of its own, and nobody else takes it over."""
    vote = _XML.replace(
        '<pw:actor source="participant" ref="finance"/>',
        '<pw:actor source="participant" ref="finance"/><pw:quorum expr="one"/>',
    ).replace('<pw:completion expr="one"/>', "")
    path = _LATE.replace("due_draft", "due_signoff")
    for clock in (
        _escalating(step="signoff") + path,
        _escalating('source="starter" within="PT1H"', step="signoff"),
    ):
        with pytest.raises(DefinitionError, match="invalid_escalation"):
            check_bundle(_bundle(clock, xml=vote))
    # Its result needs a path for each outcome.
    with pytest.raises(DefinitionError, match="unrouted_outcome"):
        check_bundle(_bundle(_escalating(step="signoff"), xml=vote))


@pytest.mark.story("US-DES-04")
@pytest.mark.parametrize("rule", ["quorum", "completion"])
def test_a_rule_without_an_expression_is_refused(rule: str) -> None:
    broken = _XML.replace("<pw:actor", f"<pw:{rule}/><pw:actor", 1)
    assert broken.index(f"<pw:{rule}/>") > broken.index('id="draft"')
    with pytest.raises(DefinitionError):
        check_bundle(_bundle(_escalating() + _LATE, xml=broken))


@pytest.mark.story("US-DES-04")
@pytest.mark.parametrize("value", ["0", "no", ""])
def test_a_timer_says_clearly_whether_it_ends_the_step(value: str) -> None:
    clock = _escalating(event=f'cancelActivity="{value}"') + _LATE
    with pytest.raises(DefinitionError, match="invalid_escalation"):
        check_bundle(_bundle(clock))


@pytest.mark.story("US-DES-04")
def test_only_a_handover_names_someone() -> None:
    ceo = '<pw:participant name="ceo" group="CEO"/></pw:participants>'
    xml = _XML.replace("</pw:participants>", ceo)
    clock = _escalating('source="participant" ref="ceo" within="PT2H"') + _LATE
    assert handed_to(check_bundle(_bundle(clock, xml=xml)).document) == {"ceo"}
    deliverable = xml.replace('recipient="starter"', 'recipient="ceo"')
    checked = check_bundle(_bundle(clock, xml=deliverable))
    assert handed_to(checked.document) == set()


@pytest.mark.story("US-DES-04")
def test_a_step_may_be_called_like_the_gateway_of_a_clock() -> None:
    named = _XML.replace('"joe_task"', '"draft.clock"')
    assert outcomes(check_bundle(_bundle("", xml=named)).document, "draft") == ["ok"]
    with pytest.raises(DefinitionError):
        check_bundle(_bundle(_escalating() + _LATE, xml=named))
