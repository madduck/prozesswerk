"""Replay single-activation checklists with unconditional parallel branches."""

from collections.abc import Sequence
from dataclasses import dataclass
from xml.etree.ElementTree import Element, SubElement, tostring

from SpiffWorkflow.bpmn.parser.BpmnParser import BpmnParser  # type: ignore[import-untyped]
from SpiffWorkflow.bpmn.workflow import BpmnWorkflow  # type: ignore[import-untyped]
from SpiffWorkflow.task import TaskState  # type: ignore[import-untyped]

from .bpmn import BPMN, parse_bpmn
from .graph import validate_graph

_PREFIX = f"{{{BPMN}}}"


@dataclass(frozen=True)
class Progress:
    """Ready BPMN step IDs in lexical order and workflow completion status."""

    ready: tuple[str, ...]
    finished: bool


def replay(xml: bytes, completed: Sequence[str]) -> Progress:
    """Rebuild checklist progress from pinned BPMN and ordered step completions.

    Raises:
        ValueError: The graph is unsupported or a completed step was not ready.
    """
    doc = parse_bpmn(xml)
    validate_graph(doc)

    # Give SpiffWorkflow only the checked topology, never uploaded expressions.
    root = Element(_PREFIX + "definitions")
    process = SubElement(root, _PREFIX + "process", id="checklist", isExecutable="true")
    for node in doc.process:
        # A timer that only informs does not route. Deployment refuses any other.
        if node.tag in (_PREFIX + "extensionElements", _PREFIX + "boundaryEvent"):
            continue
        keys: tuple[str, ...]
        if node.tag == _PREFIX + "sequenceFlow":
            if (condition := node.find(_PREFIX + "conditionExpression")) is not None:
                raise doc.error("unsupported_checklist_element", condition)
            keys = ("id", "sourceRef", "targetRef")
        elif node.tag in (
            _PREFIX + "startEvent",
            _PREFIX + "endEvent",
            _PREFIX + "userTask",
            _PREFIX + "parallelGateway",
        ):
            keys = ("id",)
        else:
            raise doc.error("unsupported_checklist_element", node)
        SubElement(process, node.tag, {key: node.attrib[key] for key in keys})

    parser = BpmnParser()
    parser.add_bpmn_str(tostring(root))
    workflow = BpmnWorkflow(parser.get_spec("checklist"), script_engine=object())
    workflow.do_engine_steps()
    for step in completed:
        ready = workflow.get_tasks(state=TaskState.READY)
        matches = [task for task in ready if task.task_spec.bpmn_id == step]
        if len(matches) != 1:
            raise ValueError("step_not_ready", step)
        workflow.run_task_from_id(matches[0].id)
        workflow.do_engine_steps()
    ready = workflow.get_tasks(state=TaskState.READY)
    return Progress(
        tuple(sorted(task.task_spec.bpmn_id for task in ready)), workflow.is_completed()
    )
