"""Calendar suggestions for start and task forms (ADR-0113)."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from prozesswerk.processes.bpmn import DefinitionError
from prozesswerk.processes.checklist import check_bundle
from prozesswerk.processes.forms import date_defaults, with_defaults

from .test_checklist import _archive

_XML = Path("examples/team-signoff/bundle/process.bpmn").read_text()
_DATE = {"type": "string", "format": "date", "maxLength": 10}
_KEY = "x-pw-default-date"


def _bundle(field: dict[str, object], zone: str = "Europe/Berlin") -> bytes:
    xml = _XML.replace(
        "<process ", f'<process pw:timeZone="{zone}" ' if zone else "<process "
    )
    return _archive(
        xml.replace('{"type": "string", "maxLength": 4096}', json.dumps(field), 1)
    )


@pytest.mark.story("US-DES-02")
@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        ({"days_from_activation": 0}, "2026-03-26"),
        ({"days_from_activation": -1}, "2026-03-25"),
        ({"days_from_activation": 5}, "2026-03-31"),
        ({"next_weekday": "thursday"}, "2026-04-02"),
        ({"next_weekday": "monday"}, "2026-03-30"),
    ],
)
def test_calendar_date(rule: dict[str, object], expected: str) -> None:
    """Use Thursday in Berlin, not Wednesday in UTC, across the clock change."""
    checked = check_bundle(_bundle({**_DATE, _KEY: rule}))
    form = checked.forms["draft"]
    defaults = date_defaults(
        checked.document, form, datetime(2026, 3, 25, 23, 30, tzinfo=UTC)
    )
    assert defaults == {"summary": expected}
    assert with_defaults(form, defaults) == {
        **form,
        "properties": {"summary": {**_DATE, "default": expected}},
    }
    assert form["properties"] == {"summary": {**_DATE, _KEY: rule}}


@pytest.mark.parametrize(
    "rule",
    [
        None,
        {},
        {"days_from_activation": True},
        {"days_from_activation": 1.5},
        {"days_from_activation": 10**12},
        {"next_weekday": "tomorrow"},
        {"days_before_deadline": 2},
        {"next_weekday": "monday", "days_from_activation": 1},
    ],
)
def test_invalid_rule(rule: object) -> None:
    """This task has no deadline to count back from."""
    with pytest.raises(DefinitionError, match="invalid_form"):
        check_bundle(_bundle({**_DATE, _KEY: rule}))


@pytest.mark.parametrize(
    "patch",
    [
        {"default": "2026-03-26"},
        {"format": "email"},
        {"type": "integer"},
        {"maxLength": 9},
        {"enum": ["2026-01-01"]},
    ],
)
def test_incompatible_field(patch: dict[str, object]) -> None:
    """A relative date needs one unambiguous date field."""
    with pytest.raises(DefinitionError, match="invalid_form"):
        check_bundle(_bundle({**_DATE, _KEY: {"days_from_activation": 1}, **patch}))


@pytest.mark.parametrize("zone", ["", "Nowhere/Missing", "../bad", "right/UTC"])
def test_zone_required(zone: str) -> None:
    """Reject an absent, malformed or unknown time zone."""
    with pytest.raises(DefinitionError, match="invalid_time_zone"):
        check_bundle(_bundle({**_DATE, _KEY: {"days_from_activation": 1}}, zone))


def test_literal() -> None:
    """Fixed dates need no clock or zone."""
    checked = check_bundle(_bundle({**_DATE, "default": "2028-02-29"}, ""))
    form = checked.forms["draft"]
    assert (
        date_defaults(checked.document, form, datetime(2026, 1, 1, tzinfo=UTC)) is None
    )
    assert with_defaults(form, None) == form
    assert with_defaults(None, None) is None
    with pytest.raises(DefinitionError, match="invalid_form"):
        check_bundle(_bundle({**_DATE, "default": "2027-02-29"}))


@pytest.mark.story("US-DES-02")
def test_a_field_without_a_date_rule_gets_no_suggestion() -> None:
    """A text field is skipped, and only the date field with a rule is suggested."""
    checked = check_bundle(_bundle({**_DATE, _KEY: {"days_from_activation": 1}}))
    form = {
        "properties": {
            "note": {"type": "string"},
            "summary": {**_DATE, _KEY: {"days_from_activation": 1}},
        }
    }
    defaults = date_defaults(
        checked.document, form, datetime(2026, 3, 25, 23, 30, tzinfo=UTC)
    )
    assert defaults == {"summary": "2026-03-27"}
