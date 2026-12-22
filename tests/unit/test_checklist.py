"""Check the ordinary checklist subset against the team sign-off example."""

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from prozesswerk.notifications.templates import TemplateError
from prozesswerk.processes.bpmn import DefinitionError
from prozesswerk.processes.bundle import BundleError
from prozesswerk.processes.checklist import check_bundle

_EXAMPLE = Path("examples/team-signoff/bundle/process.bpmn").read_text(encoding="utf-8")
_ONE = '<pw:completion expr="one"/>'
_RULE = '<pw:startRule kind="person" ref="jane"/>'


def _archive(xml: str, template: str = "Done") -> bytes:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", xml)
        archive.writestr("templates/message.txt", template)
    return data.getvalue()


@pytest.mark.parametrize("completion", [_ONE, ""])
def test_team_signoff(completion: str) -> None:
    """Explicit and default completion both require one submission."""
    xml = _EXAMPLE.replace(_ONE, completion)
    result = check_bundle(_archive(xml))
    assert result.key == result.document.process.attrib["id"] == "team_signoff"
    assert result.bundle.files["process.bpmn"] == xml.encode()
    assert result.participants["finance"].ref == "Finance"
    assert set(result.forms) == {"draft", "joe_task", "alice_task", "finalise"}
    assert result.forms["draft"]["required"] == ["summary"]


def test_starter_actor_is_accepted() -> None:
    """A step may go to the run's starter, without a participant (ADR-0092)."""
    xml = _EXAMPLE.replace('source="participant" ref="jane"', 'source="starter"')
    assert set(check_bundle(_archive(xml)).forms) == {
        "draft",
        "joe_task",
        "alice_task",
        "finalise",
    }


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('id="team_signoff"', 'id=" "'),
        ('isExecutable="true"', 'isExecutable="false"'),
        (_RULE, ""),
        (_RULE, _RULE * 2),
        (_RULE, '<pw:startRule kind="person" ref="finance"/>'),
        (_RULE, _RULE + _ONE),
        (_ONE, _ONE * 2),
        (_ONE, _ONE + "unexpected"),
        (_ONE, "</extensionElements><extensionElements>"),
        (_ONE, '<pw:completion expr="all"/>'),
        (_ONE, '<pw:quorum expr="one"/>'),
        (_ONE, '<pw:completion expr="one"><pw:veto/></pw:completion>'),
        (_ONE, "<pw:unknown/>"),
        ('source="participant" ref="jane"', 'source="previous"'),
        ('source="participant" ref="jane"', 'source="participant" ref="unknown"'),
        ('"type": "object"', '"type": "array"'),
        ('targetRef="draft"', 'targetRef="unknown"'),
        (
            'targetRef="draft"/>',
            'targetRef="draft"><conditionExpression>true</conditionExpression></sequenceFlow>',
        ),
        ('<parallelGateway id="fork"', '<serviceTask id="fork"'),
        ('<parallelGateway id="join"', '<exclusiveGateway id="join"'),
        ('<userTask id="draft"', '<userTask default="f1" id="draft"'),
        (
            "<endEvent",
            '<sequenceFlow id="extra" sourceRef="draft" targetRef="end"/><endEvent',
        ),
    ],
)
def test_reject_invalid_definition(old: str, new: str) -> None:
    """Reject invalid references and unsupported semantics at their source."""
    assert old in _EXAMPLE
    with pytest.raises(DefinitionError) as error:
        check_bundle(_archive(_EXAMPLE.replace(old, new, 1)))
    assert error.value.line > 0
    assert error.value.column > 0


def test_archive_and_templates() -> None:
    """Check even unused templates without granting placeholder access."""
    with pytest.raises(BundleError):
        check_bundle(b"not a zip")
    with pytest.raises(TemplateError, match="undeclared_placeholder"):
        check_bundle(_archive(_EXAMPLE, "{run_id}"))
