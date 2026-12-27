"""Times of day, alone or with a date, in task and start forms (ADR-0130)."""

from datetime import UTC, datetime

import pytest

from prozesswerk.processes.bpmn import DefinitionError
from prozesswerk.processes.checklist import check_bundle
from prozesswerk.processes.forms import (
    date_defaults,
    fill_defaults,
    form_errors,
    with_defaults,
)

from .test_date_defaults import _bundle

_CLOCK = {"type": "string", "format": "time-local", "maxLength": 5}
_BOTH = {"type": "string", "format": "date-time-local", "maxLength": 16}
_DAY = "x-pw-default-date"
_TIME = "x-pw-default-time"


@pytest.mark.story("US-DES-02")
@pytest.mark.parametrize(
    ("field", "value", "valid"),
    [
        (_CLOCK, "00:00", True),
        (_CLOCK, "23:59", True),
        (_CLOCK, "24:00", False),
        (_CLOCK, "9:00", False),
        (_CLOCK, "09:60", False),
        (_CLOCK, "٠٩:٠٠", False),
        (_BOTH, "2028-02-29T09:30", True),
        (_BOTH, "2027-02-29T09:30", False),
        (_BOTH, "2028-02-29 09:30", False),
        (_BOTH, "2028-02-29", False),
        (_BOTH, "T09:30", False),
    ],
)
def test_values(field: dict[str, object], value: str, valid: bool) -> None:
    """Hours and minutes are required and nothing smaller is accepted."""
    form = {"type": "object", "properties": {"at": field}}
    assert form_errors(form, {"at": value}) == ({} if valid else {"at": "format"})


@pytest.mark.parametrize("field", [_CLOCK, _BOTH])
def test_seconds_and_other_types(field: dict[str, object]) -> None:
    """Seconds are refused whatever the length allows, and a number has a wrong type."""
    form = {"type": "object", "properties": {"at": {**field, "maxLength": 30}}}
    for value in ("09:30:00", "2028-02-29T09:30:00", "2028-02-29T09:30Z"):
        assert form_errors(form, {"at": value}) == {"at": "format"}
    assert form_errors(form, {"at": 930}) == {"at": "type"}


@pytest.mark.story("US-DES-02")
@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ({}, {}),
        ({"default": "2028-02-29T09:30"}, {"default": "2028-02-29T09:30"}),
        ({_TIME: "09:30"}, {_TIME: "09:30"}),
        ({_DAY: "2028-02-29"}, {_DAY: "2028-02-29"}),
        ({_DAY: {"days_from_activation": 1}}, {_DAY: "2026-03-27"}),
        (
            {_DAY: {"next_weekday": "monday"}, _TIME: "09:30"},
            {"default": "2026-03-30T09:30"},
        ),
        ({_DAY: "2028-02-29", _TIME: "09:30"}, {"default": "2028-02-29T09:30"}),
    ],
)
def test_each_part_has_its_own_default(
    extra: dict[str, object], expected: dict[str, object]
) -> None:
    """Both parts make a default to store. One part alone is only a suggestion."""
    checked = check_bundle(_bundle({**_BOTH, **extra}))
    form = checked.forms["draft"]
    at = datetime(2026, 3, 25, 23, 30, tzinfo=UTC)
    shown = with_defaults(form, date_defaults(checked.document, form, at))
    assert shown == {**form, "properties": {"summary": {**_BOTH, **expected}}}
    stored = {"summary": expected["default"]} if "default" in expected else {}
    assert fill_defaults(shown, {}) == (stored, {})


@pytest.mark.story("US-DES-02")
def test_a_time_has_a_default() -> None:
    """A time alone uses the ordinary default, which can also be fixed."""
    field = {**_CLOCK, "default": "09:30", "x-pw-read-only": True}
    form = check_bundle(_bundle(field)).forms["draft"]
    assert fill_defaults(form, {}) == ({"summary": "09:30"}, {})
    assert fill_defaults(form, {"summary": "10:00"})[1] == {"summary": "read_only"}


@pytest.mark.parametrize(
    "field",
    [
        {**_CLOCK, "default": "9:30"},
        {**_CLOCK, "default": "09:30:00", "maxLength": 8},
        {**_CLOCK, _TIME: "09:30"},
        {**_CLOCK, _DAY: {"days_from_activation": 1}},
        {**_BOTH, "default": "2028-02-29"},
        {**_BOTH, _TIME: "24:00"},
        {**_BOTH, _TIME: 930},
        {**_BOTH, _TIME: "09:30", "default": "2028-02-29T09:30"},
        {**_BOTH, _TIME: "09:30", "maxLength": 15},
        {**_BOTH, _TIME: "09:30", "x-pw-read-only": True},
        {**_BOTH, _DAY: "2027-02-29"},
        {**_BOTH, _DAY: {"days_before_deadline": 1}},
        {"type": "string", "format": "date", "maxLength": 16, _TIME: "09:30"},
        {"type": "string", "format": "date", "maxLength": 10, _DAY: "2028-02-29"},
        {"type": "string", "maxLength": 16, _TIME: "09:30"},
    ],
)
def test_invalid_defaults(field: dict[str, object]) -> None:
    """A default must fit its part, and only a date with a time has two parts."""
    with pytest.raises(DefinitionError, match="invalid_form"):
        check_bundle(_bundle(field))


@pytest.mark.story("US-DES-02")
@pytest.mark.parametrize(
    "field",
    [
        _CLOCK,
        _BOTH,
        {"type": "array", "maxItems": 2, "items": _CLOCK},
    ],
)
def test_a_time_needs_a_zone(field: dict[str, object]) -> None:
    """A time means nothing without a zone, also inside a list."""
    check_bundle(_bundle(field))
    with pytest.raises(DefinitionError, match="invalid_time_zone"):
        check_bundle(_bundle(field, ""))
