"""Check the start form and its first actor at deployment (ADR-0079)."""

import json
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from prozesswerk.processes.bpmn import DefinitionError, parse_bpmn
from prozesswerk.processes.checklist import check_bundle
from prozesswerk.processes.forms import start_form

_EXAMPLE = Path("examples/team-signoff/bundle/process.bpmn").read_text(encoding="utf-8")
_START = '<startEvent id="start"/>'
_FLOW = '<sequenceFlow id="f0" sourceRef="start" targetRef="draft"/>'
_FORM = {
    "type": "object",
    "required": ["note"],
    "properties": {
        "note": {"type": "string", "maxLength": 200},
        "first_participant": {
            "type": "string",
            "maxLength": 16,
            "enum": ["jane", "finance"],
        },
    },
}


def _archive(xml: str) -> bytes:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", xml)
    return data.getvalue()


def _with_form(schema: str, flow: str = _FLOW) -> str:
    replacement = (
        '<startEvent id="start"><extensionElements>'
        f"<pw:startForm>{schema}</pw:startForm>"
        "</extensionElements></startEvent>"
    )
    return _EXAMPLE.replace(_START, replacement).replace(_FLOW, flow)


def test_start_form_is_checked_and_read_back() -> None:
    """A valid start form deploys and can be read from the start event."""
    xml = _with_form(json.dumps(_FORM))
    result = check_bundle(_archive(xml))
    assert result.key == "team_signoff"
    assert start_form(parse_bpmn(xml.encode()))[1] == _FORM


def test_start_form_may_omit_the_first_participant() -> None:
    """Kickoff data may carry other fields, leaving the first step as declared."""
    form = {"type": "object", "properties": {"note": _FORM["properties"]["note"]}}
    xml = _with_form(json.dumps(form))
    assert check_bundle(_archive(xml)).key == "team_signoff"


def test_example_without_start_form_still_checks() -> None:
    """Definitions without a start form deploy as before."""
    assert start_form(parse_bpmn(_EXAMPLE.encode())) is None
    assert check_bundle(_archive(_EXAMPLE)).key == "team_signoff"


@pytest.mark.parametrize(
    "schema",
    [
        '{"type": "array"}',
        '{"type": "object", "properties": {"note": {"type": "string"}}}',
        (
            '{"type": "object", "properties": {"first_participant": {"type": "string",'
            ' "maxLength": 16}}}'
        ),
        (
            '{"type": "object", "properties": {"first_participant": {"type": "string",'
            ' "maxLength": 16, "enum": ["unknown"]}}}'
        ),
        (
            '{"type": "object", "properties": {"first_participant": {"type": "string",'
            ' "maxLength": 16, "enum": []}}}'
        ),
        (
            '{"type": "object", "properties": {"first_participant": {"type": "integer",'
            ' "maxLength": 16, "enum": ["jane"]}}}'
        ),
        '{"type": "object", "properties": {"first_participant": true}}',
        "not json",
    ],
)
def test_invalid_start_forms_are_refused(schema: str) -> None:
    """Start forms use the checked object schema and only declared participants."""
    with pytest.raises(DefinitionError) as error:
        check_bundle(_archive(_with_form(schema)))
    assert error.value.code == "invalid_start_form"


def test_first_participant_must_lead_directly_to_a_user_task() -> None:
    """The first actor replaces the first step's participant, so the step must be a task."""
    gateway = (
        '<sequenceFlow id="f0" sourceRef="start" targetRef="gate"/>'
        '<parallelGateway id="gate"/>'
        '<sequenceFlow id="g0" sourceRef="gate" targetRef="draft"/>'
    )
    with pytest.raises(DefinitionError) as error:
        check_bundle(_archive(_with_form(json.dumps(_FORM), gateway)))
    assert error.value.code == "invalid_start_form"


def test_first_participant_cannot_lead_to_a_starter_step() -> None:
    """The first actor replaces a participant, so the first step must have one."""
    xml = _with_form(json.dumps(_FORM)).replace(
        'source="participant" ref="jane"', 'source="starter"'
    )
    with pytest.raises(DefinitionError) as error:
        check_bundle(_archive(xml))
    assert error.value.code == "invalid_start_form"


def test_start_form_is_refused_outside_the_start_event() -> None:
    """Only the start event may carry a start form."""
    xml = _EXAMPLE.replace(
        "<pw:form>",
        "<pw:startForm>{}</pw:startForm><pw:form>",
        1,
    )
    with pytest.raises(DefinitionError) as error:
        check_bundle(_archive(xml))
    assert error.value.code == "unsupported_extension"


_ASSIGN = Path("examples/assign-work/bundle/process.bpmn").read_text(encoding="utf-8")


def test_a_start_form_may_name_the_first_actor() -> None:
    """A step may take its actor from a required people field of the start form."""
    assert check_bundle(_archive(_ASSIGN)).key == "assign_work"


@pytest.mark.parametrize(
    ("old", "new", "code"),
    [
        ('"x-pw-people": "board"', '"x-pw-people": "other"', "invalid_pool"),
        ('"x-pw-people": "board"', '"x-pw-person": "other"', "invalid_person"),
        ('"required": ["responsible"]', '"required": []', "invalid_actor"),
        ('field="responsible"', 'field="other"', "invalid_actor"),
        ('source="field" step="start"', 'source="field" step="end"', "invalid_actor"),
        (
            '"items": {"type": "string",',
            '"items": {"x-pw-people": "board", "type": "string",',
            "invalid_start_form",
        ),
    ],
)
def test_people_in_start_forms_are_checked(old: str, new: str, code: str) -> None:
    """Start forms follow the rules that task forms follow for people (ADR-0110)."""
    assert _ASSIGN.count(old) == 1
    with pytest.raises(DefinitionError) as error:
        check_bundle(_archive(_ASSIGN.replace(old, new)))
    assert error.value.code == code


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('field="note"', 'field="other"'),
        ('<pw:input step="start"', '<pw:input step="end"'),
    ],
)
def test_inputs_from_the_start_form_are_checked(old: str, new: str) -> None:
    """An input must name a field that the start form declares (ADR-0111)."""
    assert _ASSIGN.count(old) == 1
    with pytest.raises(DefinitionError) as error:
        check_bundle(_archive(_ASSIGN.replace(old, new)))
    assert error.value.code == "invalid_input"


def test_inputs_need_a_start_form() -> None:
    """Without a start form, the start event has no fields to share."""
    xml = _EXAMPLE.replace(
        '<pw:completion expr="one"/>',
        '<pw:completion expr="one"/><pw:input step="start" field="note"/>',
        1,
    )
    with pytest.raises(DefinitionError) as error:
        check_bundle(_archive(xml))
    assert error.value.code == "invalid_input"
