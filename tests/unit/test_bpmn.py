"""T-15: reject dangerous XML before sending anything to a workflow parser."""

from pathlib import Path

import pytest

from prozesswerk.processes.bpmn import BPMN, PW, DefinitionError, parse_bpmn


def _document(body: str) -> bytes:
    return f'''<definitions xmlns="{BPMN}" xmlns:pw="{PW}">
  <process id="test" name="Test">
    <startEvent id="start"/>
    {body}
    <endEvent id="end"/>
  </process>
</definitions>'''.encode()


def test_read_team_example_without_changing_it() -> None:
    doc = parse_bpmn(Path("examples/team-signoff/bundle/process.bpmn").read_bytes())
    assert doc.process.get("id") == "team_signoff"
    assert doc.lines[doc.process] == 5
    steps = doc.process.findall(f"{{{BPMN}}}userTask")
    assert len(steps) == 5
    assert (
        steps[0].find(f"{{{BPMN}}}extensionElements/{{{PW}}}actor").get("ref") == "jane"
    )
    assert "summary" in steps[0].findtext(f"{{{BPMN}}}extensionElements/{{{PW}}}form")


@pytest.mark.parametrize(
    "dtd",
    [
        '<!DOCTYPE definitions SYSTEM "https://example.org/external.dtd">',
        '<!DOCTYPE definitions [<!ENTITY file SYSTEM "file:///not-read">]>',
        '<!DOCTYPE definitions [<!ENTITY base "a">'
        + "".join(
            f'<!ENTITY b{i} "' + ("&base;" if i == 0 else f"&b{i - 1};") * 10 + '">'
            for i in range(10)
        )
        + "]>",
    ],
)
def test_t15_forbid_dtd_before_resolution(dtd: str) -> None:
    for encoding in ["utf-8", "utf-16"]:
        with pytest.raises(DefinitionError, match="doctype_forbidden") as exc:
            parse_bpmn((dtd + "<definitions>&b9;</definitions>").encode(encoding))
        assert exc.value.line == 1


@pytest.mark.parametrize(
    "tag",
    [
        "scriptTask",
        "subProcess",
        "callActivity",
        "businessRuleTask",
        "intermediateCatchEvent",
        "messageEventDefinition",
        "signalEventDefinition",
        "multiInstanceLoopCharacteristics",
    ],
)
def test_unsupported_element_names_location(tag: str) -> None:
    with pytest.raises(DefinitionError, match="unsupported_element") as exc:
        parse_bpmn(_document(f'<{tag} id="forbidden"/>'))
    assert exc.value.element == tag
    assert exc.value.line == 4 and exc.value.column == 5


@pytest.mark.parametrize(
    "body",
    [
        '<userTask xmlns="https://example.org/untrusted"/>',
        "<pw:actor/>",
        "<userTask><extensionElements><scriptTask/></extensionElements></userTask>",
        "<userTask><extensionElements><pw:actor><scriptTask/></pw:actor></extensionElements></userTask>",
        "<userTask><standardLoopCharacteristics/></userTask>",
        "<serviceTask><extensionElements><pw:call><input/></pw:call></extensionElements></serviceTask>",
        "<process/>",
        "<sequenceFlow><userTask/></sequenceFlow>",
    ],
)
def test_namespace_or_parent_cannot_bypass_subset(body: str) -> None:
    with pytest.raises(DefinitionError, match="unsupported_element"):
        parse_bpmn(_document(body))


@pytest.mark.parametrize("encoding", ["unknown", "utf-7", "utf-32"])
def test_unsupported_encoding(encoding: str) -> None:
    with pytest.raises(DefinitionError, match="invalid_xml"):
        parse_bpmn(
            f'<?xml version="1.0" encoding="{encoding}"?><definitions/>'.encode()
        )


def test_invalid_document() -> None:
    for xml in [b"<definitions/>", b"<process/>"]:
        with pytest.raises(DefinitionError, match="unsupported_element"):
            parse_bpmn(xml)
    with pytest.raises(DefinitionError, match="invalid_xml") as exc:
        parse_bpmn(_document("<userTask></other>"))
    assert exc.value.line == 4
    for body in ["", "<process/><process/>"]:
        with pytest.raises(DefinitionError, match="process_count"):
            parse_bpmn(f'<definitions xmlns="{BPMN}">{body}</definitions>'.encode())


def test_nested_timer_and_condition() -> None:
    doc = parse_bpmn(
        _document("""<exclusiveGateway id="g" default="f"/>
    <sequenceFlow id="f"><conditionExpression>count &lt; 2</conditionExpression></sequenceFlow>
    <boundaryEvent id="timeout" attachedToRef="task"><timerEventDefinition><timeDate>2026-03-01</timeDate></timerEventDefinition></boundaryEvent>
    <serviceTask id="s"><extensionElements><pw:call tool="test"><pw:input name="a" expr="b"/></pw:call></extensionElements></serviceTask>""")
    )
    assert doc.process.findtext(f".//{{{BPMN}}}conditionExpression") == "count < 2"
