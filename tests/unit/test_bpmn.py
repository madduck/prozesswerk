"""T-15: reject dangerous XML before sending anything to a workflow parser."""

from pathlib import Path
from xml.etree.ElementTree import canonicalize, tostring

import pytest

from prozesswerk.processes.bpmn import (
    BPMN,
    BPMNDI,
    DC,
    DD,
    PW,
    DefinitionError,
    parse_bpmn,
)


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


_DIAGRAM = f"""<di:BPMNDiagram xmlns:di="{BPMNDI}" xmlns:dc="{DC}" xmlns:dd="{DD}" id="d">
  <di:BPMNPlane id="p" bpmnElement="test">
    <di:BPMNShape id="s" bpmnElement="start"><dc:Bounds x="1" y="2"/></di:BPMNShape>
    <di:BPMNEdge id="e" bpmnElement="f"><dd:waypoint x="1" y="2"/></di:BPMNEdge>
  </di:BPMNPlane>
</di:BPMNDiagram>"""


def test_modeler_output_leaves_no_trace_in_the_document() -> None:
    """Positions and flow references are for the modeler only (ADR-0107)."""
    task = '<userTask id="t">{}</userTask>'
    plain = parse_bpmn(_document(task.format("")))
    drawn = _document(
        task.format("<incoming>f</incoming><outgoing>g</outgoing>")
    ).replace(b"</definitions>", f"{_DIAGRAM}</definitions>".encode())
    doc = parse_bpmn(drawn)
    assert canonicalize(tostring(doc.process)) == canonicalize(tostring(plain.process))
    assert len(doc.lines) == len(plain.lines)


@pytest.mark.parametrize(
    "body",
    [
        f'<di:BPMNDiagram xmlns:di="{BPMNDI}"/>',
        "<userTask><incoming><scriptTask/></incoming></userTask>",
    ],
)
def test_modeler_elements_only_where_the_modeler_writes_them(body: str) -> None:
    with pytest.raises(DefinitionError, match="unsupported_element"):
        parse_bpmn(_document(body))


@pytest.mark.parametrize(
    "content",
    ["<process/>", '<x xmlns="https://example.org/x"/>', f'<a xmlns="{PW}"/>'],
)
def test_diagram_holds_only_diagram_elements(content: str) -> None:
    diagram = f'<di:BPMNDiagram xmlns:di="{BPMNDI}">{content}</di:BPMNDiagram>'
    xml = _document("").replace(b"</definitions>", f"{diagram}</definitions>".encode())
    with pytest.raises(DefinitionError, match="unsupported_element"):
        parse_bpmn(xml)


@pytest.mark.parametrize("encoding", ["unknown", "utf-7", "utf-32"])
def test_unsupported_encoding(encoding: str) -> None:
    with pytest.raises(DefinitionError, match="invalid_xml"):
        parse_bpmn(
            f'<?xml version="1.0" encoding="{encoding}"?><definitions/>'.encode()
        )


@pytest.mark.parametrize(
    ("body", "step"),
    [
        ('<scriptTask id="forbidden"/>', "forbidden"),
        ('<userTask id="t"><loop/></userTask>', "t"),
        ("<scriptTask/>", "test"),
        (
            '<userTask id="t"><extensionElements><pw:actor id="x"><task/></pw:actor>'
            "</extensionElements></userTask>",
            "t",
        ),
    ],
)
def test_error_names_the_nearest_element_with_an_id(body: str, step: str) -> None:
    with pytest.raises(DefinitionError) as exc:
        parse_bpmn(_document(body))
    assert exc.value.element_id == step


def test_semantic_error_names_the_step() -> None:
    doc = parse_bpmn(
        _document(
            '<userTask id="t"><extensionElements><pw:actor/></extensionElements></userTask>'
        )
    )
    (actor,) = doc.process.iter(f"{{{PW}}}actor")
    assert doc.error("invalid_actor", actor).element_id == "t"
    assert doc.error("end_required", doc.process).element_id == "test"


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
