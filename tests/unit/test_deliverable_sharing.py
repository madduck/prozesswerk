"""Deployment checks for field-level sharing between tasks and at completion."""

from io import BytesIO
from zipfile import ZipFile

import pytest

from prozesswerk.processes.bpmn import BPMN, PW, DefinitionError
from prozesswerk.processes.checklist import check_bundle

_FORM = '<pw:form>{"type":"object","properties":{"summary":{},"extra":{}}}</pw:form>'
_XML = f"""<definitions xmlns="{BPMN}" xmlns:pw="{PW}">
  <process id="sharing">
    <extensionElements>
      <pw:participants>
        <pw:participant name="joe" person="joe"/>
        <pw:participant name="finance" group="Finance"/>
      </pw:participants>
      <pw:startRule kind="person" ref="joe"/>
    </extensionElements>
    <startEvent id="start"/>
    <parallelGateway id="fork"/>
    <parallelGateway id="join"/>
    <endEvent id="end"/>
"""
for _task in ("draft", "signoff", "joe_task", "alice_task", "finalise"):
    _XML += f'<userTask id="{_task}"><extensionElements><pw:actor source="participant" ref="joe"/>'
    if _task in ("draft", "alice_task"):
        _XML += _FORM
    _XML += "</extensionElements></userTask>"
for _index, (_source, _target) in enumerate(
    [
        ("start", "draft"),
        ("draft", "signoff"),
        ("signoff", "fork"),
        ("fork", "joe_task"),
        ("fork", "alice_task"),
        ("joe_task", "join"),
        ("alice_task", "join"),
        ("join", "finalise"),
        ("finalise", "end"),
    ]
):
    _XML += (
        f'<sequenceFlow id="f{_index}" sourceRef="{_source}" targetRef="{_target}"/>'
    )
_XML += "</process></definitions>"
_INPUT = '<pw:input step="draft" field="summary"/>'
_GRANT = '<pw:deliverable field="summary" recipient="starter"/>'


def _bundle(task: str, extensions: str, xml: str = _XML) -> bytes:
    start = xml.index("<extensionElements>", xml.index(f'<userTask id="{task}"'))
    end = xml.index("</extensionElements>", start)
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", xml[:end] + extensions + xml[end:])
    return data.getvalue()


def test_repeated_inputs_across_join() -> None:
    """Two different fields can cross several flows and a parallel join."""
    check_bundle(_bundle("finalise", _INPUT + _INPUT.replace("summary", "extra")))


def test_distinct_recipients() -> None:
    """The same field can go to the starter, a person and a group."""
    check_bundle(
        _bundle(
            "draft",
            "".join(
                _GRANT.replace("starter", name)
                for name in ("starter", "joe", "finance")
            ),
        )
    )


@pytest.mark.parametrize(
    "task,source",
    [
        ("draft", "draft"),
        ("draft", "alice_task"),
        ("joe_task", "fork"),
        ("draft", "missing"),
        ("joe_task", "alice_task"),
    ],
)
def test_only_strict_upstream_tasks(task: str, source: str) -> None:
    """Reject self, downstream, gateway, unknown and sibling references."""
    with pytest.raises(DefinitionError, match="invalid_input"):
        check_bundle(_bundle(task, _INPUT.replace("draft", source)))


@pytest.mark.parametrize(
    "task,extension",
    [
        ("signoff", _INPUT * 2),
        ("signoff", _INPUT.replace("summary", "secret")),
        ("signoff", _INPUT.replace(' step="draft"', "")),
        ("signoff", _INPUT.replace("/>", ' extra="1"/>')),
        ("draft", _GRANT * 2),
        ("draft", _GRANT.replace("starter", "unknown")),
        ("draft", _GRANT.replace(' recipient="starter"', "")),
        ("draft", _GRANT.replace(' field="summary"', "")),
        ("draft", _GRANT.replace("summary", "secret")),
        ("draft", _GRANT.replace("/>", ' step="draft"/>')),
        ("signoff", _GRANT),
    ],
)
def test_invalid_sharing(task: str, extension: str) -> None:
    """Reject duplicate, malformed and undeclared grants."""
    with pytest.raises(DefinitionError):
        check_bundle(_bundle(task, extension))


def test_ambiguous_starter() -> None:
    """A participant named starter is ambiguous only when used as a recipient."""
    xml = _XML.replace(
        "</pw:participants>",
        '<pw:participant name="starter" person="sam"/></pw:participants>',
    )
    check_bundle(_bundle("draft", _GRANT.replace("starter", "finance"), xml))
    with pytest.raises(DefinitionError, match="invalid_deliverable"):
        check_bundle(_bundle("draft", _GRANT, xml))
