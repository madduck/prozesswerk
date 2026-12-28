"""Replay single-activation checklists whose branches depend on step outcomes."""

from collections.abc import Sequence
from dataclasses import dataclass
from xml.etree.ElementTree import Element, SubElement, tostring

from SpiffWorkflow.bpmn.parser.BpmnParser import BpmnParser  # type: ignore[import-untyped]
from SpiffWorkflow.bpmn.workflow import BpmnWorkflow  # type: ignore[import-untyped]
from SpiffWorkflow.task import Task, TaskState  # type: ignore[import-untyped]

from .bpmn import BPMN, OUTCOME, parse_bpmn
from .graph import path_for, return_flows, validate_graph

_PREFIX = f"{{{BPMN}}}"


@dataclass(frozen=True)
class Progress:
    """Ready BPMN step IDs in lexical order and workflow completion status.

    `ends` has the IDs of the end events reached, in file order.
    """

    ready: tuple[str, ...]
    finished: bool
    ends: tuple[str, ...] = ()


class _Outcomes:
    """Answer which flow leaves a gateway from the outcome of the step before it."""

    def __init__(self, steps: dict[str, str]) -> None:
        self.steps = steps
        self.known: dict[str, str] = {}

    def evaluate(
        self, task: Task, expression: str, external_context: object = None
    ) -> bool:
        return self.known[self.steps[task.task_spec.bpmn_id]] == expression


def replay(xml: bytes, completed: Sequence[tuple[str, str]]) -> Progress:
    """Rebuild checklist progress from pinned BPMN and ordered step outcomes.

    Raises:
        ValueError: The graph is unsupported or a completed step was not ready.
    """
    doc = parse_bpmn(xml)
    validate_graph(doc)

    # Give SpiffWorkflow only the checked topology, never uploaded expressions.
    root = Element(_PREFIX + "definitions")
    process = SubElement(root, _PREFIX + "process", id="checklist", isExecutable="true")
    back = return_flows(doc)
    before = {}
    for node in doc.process:
        if node in back:  # The engine sends the run back itself.
            continue
        # Reading the file turned a path from a timer into one by outcome (ADR-0131).
        if node.tag in (_PREFIX + "extensionElements", _PREFIX + "boundaryEvent"):
            continue
        keys: tuple[str, ...]
        if node.tag == _PREFIX + "sequenceFlow":
            if (condition := node.find(_PREFIX + "conditionExpression")) is not None:
                raise doc.error("unsupported_checklist_element", condition)
            keys = ("id", "sourceRef", "targetRef")
            before[node.attrib["targetRef"]] = node.attrib["sourceRef"]
        elif node.tag in (
            _PREFIX + "startEvent",
            _PREFIX + "endEvent",
            _PREFIX + "userTask",
            _PREFIX + "parallelGateway",
            _PREFIX + "exclusiveGateway",
        ):
            keys = ("id",)
        else:
            raise doc.error("unsupported_checklist_element", node)
        copy = SubElement(process, node.tag, {key: node.attrib[key] for key in keys})
        if (outcome := node.get(OUTCOME)) is not None:
            SubElement(copy, _PREFIX + "conditionExpression").text = outcome

    parser = BpmnParser()
    parser.add_bpmn_str(tostring(root))
    outcomes = _Outcomes(before)
    workflow = BpmnWorkflow(parser.get_spec("checklist"), script_engine=outcomes)
    workflow.do_engine_steps()
    for step, outcome in completed:
        outcomes.known[step] = path_for(doc, step, outcome)
        ready = workflow.get_tasks(state=TaskState.READY)
        matches = [task for task in ready if task.task_spec.bpmn_id == step]
        if len(matches) != 1:
            raise ValueError("step_not_ready", step)
        workflow.run_task_from_id(matches[0].id)
        workflow.do_engine_steps()
    ready = workflow.get_tasks(state=TaskState.READY)
    reached = {
        task.task_spec.bpmn_id for task in workflow.get_tasks(state=TaskState.COMPLETED)
    }
    ends = (end.attrib["id"] for end in doc.process.findall(_PREFIX + "endEvent"))
    return Progress(
        tuple(sorted(task.task_spec.bpmn_id for task in ready)),
        workflow.is_completed(),
        tuple(end for end in ends if end in reached),
    )
