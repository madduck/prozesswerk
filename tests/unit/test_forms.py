"""Server-side checks for optional user task forms."""

from pathlib import Path

import pytest

from prozesswerk.processes.bpmn import BPMN, PW, DefinitionError, parse_bpmn
from prozesswerk.processes.forms import form_errors, task_forms


def test_checklist_forms() -> None:
    forms = task_forms(
        parse_bpmn(Path("examples/team-signoff/bundle/process.bpmn").read_bytes())
    )
    assert set(forms) == {"draft", "joe_task", "alice_task", "finalise"}
    assert not form_errors(None, {})
    assert form_errors(None, {"extra": 1}) == {"extra": "unexpected"}
    for value in (None, "", [], 123, "x" * 4097):
        assert "summary" in form_errors(forms["draft"], {"summary": value})
    assert form_errors(forms["draft"], {}) == {"summary": "required"}
    assert not form_errors(forms["finalise"], {"deliverable": "ready"})


def _forms(content: str) -> dict[str, dict[str, object]]:
    return task_forms(
        parse_bpmn(
            f'''<definitions xmlns="{BPMN}" xmlns:pw="{PW}"><process>
    <userTask id="a"><extensionElements>{content}</extensionElements></userTask>
    </process></definitions>'''.encode()
        )
    )


@pytest.mark.parametrize(
    "content",
    [
        "<pw:form/>",
        "<pw:form/><pw:form/>",
        "<pw:form><pw:x/></pw:form>",
        *[
            f"<pw:form>{value}</pw:form>"
            for value in [
                "[]",
                "{}",
                '{"type":"object","required":1}',
                '{"type":"object","properties":{"a":{"type":"string"}}}',
                '{"type":"object","properties":{"a":{"type":"array"}}}',
                '{"type":"object","$ref":"https://example.org/other"}',
                '{"type":"object","$ref":"#/missing"}',
                '{"type":"object","$ref":"#"}',
                '{"type":"object","$ref":"#/$defs/missing"}',
                '{"type":"object","$defs":{"a":{"$ref":"#/$defs/a"}}}',
                '{"type":"object","$schema":"https://example.org/schema"}',
            ]
        ],
    ],
)
def test_invalid_form(content: str) -> None:
    with pytest.raises(DefinitionError, match="invalid_form") as error:
        _forms(content)
    assert error.value.line == 2


def test_local_reference_and_zero() -> None:
    schema = _forms(
        """<pw:form>{"type":"object","additionalProperties":false,"$defs":{"item":{"type":"integer"}},"properties":{"items":{"type":"array","maxItems":2,"items":{"$ref":"#/$defs/item"}}}}</pw:form>"""
    )["a"]
    assert not form_errors(schema, {"items": [0]})
    assert form_errors(schema, {"items": [1, 2, 3]}) == {"items": "maxItems"}
    assert form_errors(schema, {"items": ["x"]}) == {"items": "type"}
