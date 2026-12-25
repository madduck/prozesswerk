"""Check topology without executing conditions or starting a workflow."""

from graphlib import CycleError, TopologicalSorter
from xml.etree.ElementTree import Element

from .bpmn import BPMN, Document

_PREFIX = f"{{{BPMN}}}"


def steps_in_order(doc: Document) -> list[Element]:
    """Return the user tasks of a checked process so that each follows its sources."""
    nodes = {
        node.attrib["id"]: node
        for node in doc.process
        if node.tag not in (_PREFIX + "extensionElements", _PREFIX + "sequenceFlow")
    }
    order: TopologicalSorter[str] = TopologicalSorter({key: () for key in nodes})
    for flow in doc.process.findall(_PREFIX + "sequenceFlow"):
        order.add(flow.attrib["targetRef"], flow.attrib["sourceRef"])
    return [
        nodes[key]
        for key in order.static_order()
        if nodes[key].tag == _PREFIX + "userTask"
    ]


def next_steps(doc: Document, step: str) -> set[str]:
    """Return the user tasks reached from a step without passing another one."""
    nodes = {node.get("id", ""): node.tag for node in doc.process}
    flows = doc.process.findall(_PREFIX + "sequenceFlow")
    found: set[str] = set()
    pending = [step]
    while pending:
        source = pending.pop()
        for flow in flows:
            if flow.attrib["sourceRef"] == source:
                target = flow.attrib["targetRef"]
                if nodes[target] == _PREFIX + "userTask":
                    found.add(target)
                else:
                    pending.append(target)
    return found


def steps_after(doc: Document, step: str) -> set[str]:
    """Return every user task that a step leads to."""
    found: set[str] = set()
    pending = {step}
    while pending:
        pending = {n for s in pending for n in next_steps(doc, s)} - found
        found |= pending
    return found


def validate_graph(doc: Document) -> None:
    """Check the acyclic graph, flow endpoints, timer attachments and defaults.

    Raises:
        DefinitionError: A graph rule fails at the reported XML element.
    """
    nodes: dict[str, Element] = {}
    flows: dict[str, Element] = {}
    for node in doc.process:
        if node.tag == _PREFIX + "extensionElements":
            continue
        key = node.get("id", "")
        if not key.strip():
            raise doc.error("missing_id", node)
        if key in nodes or key in flows:
            raise doc.error("duplicate_id", node)
        if node.tag == _PREFIX + "sequenceFlow":
            flows[key] = node
        else:
            nodes[key] = node
    if len(doc.process.findall(_PREFIX + "startEvent")) != 1:
        raise doc.error("start_count", doc.process)
    if doc.process.find(_PREFIX + "endEvent") is None:
        raise doc.error("end_required", doc.process)

    incoming: dict[str, set[str]] = {key: set() for key in nodes}
    outgoing: dict[str, set[str]] = {key: set() for key in nodes}
    for key, node in nodes.items():
        if node.tag == _PREFIX + "boundaryEvent":
            attached = node.get("attachedToRef", "")
            if (
                attached not in nodes
                or nodes[attached].tag != _PREFIX + "userTask"
                or len(node.findall(_PREFIX + "timerEventDefinition")) != 1
            ):
                raise doc.error("invalid_boundary", node)
            incoming[key].add(attached)
    for key, flow in flows.items():
        source = flow.get("sourceRef", "")
        target = flow.get("targetRef", "")
        if source not in nodes or target not in nodes:
            raise doc.error("unknown_node", flow)
        if nodes[source].tag == _PREFIX + "endEvent" or nodes[target].tag in (
            _PREFIX + "startEvent",
            _PREFIX + "boundaryEvent",
        ):
            raise doc.error("invalid_flow", flow)
        incoming[target].add(source)
        outgoing[source].add(key)
    try:
        TopologicalSorter(incoming).prepare()
    except CycleError as error:
        raise doc.error("cycle", nodes[error.args[1][0]]) from error
    # In a DAG with one start, every other node needs a predecessor.
    for key, node in nodes.items():
        if node.tag != _PREFIX + "startEvent" and not incoming[key]:
            raise doc.error("unreachable_node", node)
        if (
            node.tag not in (_PREFIX + "endEvent", _PREFIX + "boundaryEvent")
            and not outgoing[key]
        ):
            raise doc.error("dead_end", node)
        if node.tag == _PREFIX + "exclusiveGateway":
            default = node.get("default")
            if len(outgoing[key]) > 1 and default is None:
                raise doc.error("missing_default", node)
            if default is not None and default not in outgoing[key]:
                raise doc.error("invalid_default", node)
