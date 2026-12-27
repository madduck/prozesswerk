"""Check topology without executing conditions or starting a workflow."""

from collections import defaultdict
from collections.abc import Mapping
from graphlib import CycleError, TopologicalSorter
from xml.etree.ElementTree import Element

from .bpmn import BPMN, OUTCOME, Document

_PREFIX = f"{{{BPMN}}}"


def _reached(edges: Mapping[str, set[str]], source: str) -> set[str]:
    """Return a node and everything that follows from it."""
    found = {source}
    pending = [source]
    while pending:
        new = edges.get(pending.pop(), set()) - found
        found |= new
        pending.extend(new)
    return found


def return_flows(doc: Document) -> list[Element]:
    """Return the flows that send a run back to an earlier step (ADR-0127).

    Only the flow of an outcome other than `ok` can do that. Flows are added in the
    order in which a run can reach them, and one that would close a circle goes back.
    """
    edges: dict[str, set[str]] = defaultdict(set)
    later = []
    for flow in doc.process.findall(_PREFIX + "sequenceFlow"):
        if flow.get(OUTCOME, "ok") == "ok":
            edges[flow.attrib["sourceRef"]].add(flow.attrib["targetRef"])
        else:
            later.append(flow)
    start = doc.process.find(_PREFIX + "startEvent")
    assert start is not None
    back = []
    while later:
        reached = _reached(edges, start.attrib["id"])
        flow = next((f for f in later if f.attrib["sourceRef"] in reached), later[0])
        later.remove(flow)
        source, target = flow.attrib["sourceRef"], flow.attrib["targetRef"]
        if source in _reached(edges, target):
            back.append(flow)
        else:
            edges[source].add(target)
    return back


def path_for(doc: Document, step: str, outcome: str) -> str:
    """Return the outcome whose path a step takes when it ends like this.

    A vote that falls short takes the path of a block, unless it has its own
    (ADR-0129).
    """
    flows = doc.process.findall(_PREFIX + "sequenceFlow")
    after = {f.get("targetRef") for f in flows if f.get("sourceRef") == step}
    named = {f.get(OUTCOME) for f in flows if f.get("sourceRef") in after}
    if outcome == "expired" and "expired" not in named and "veto" in named:
        return "veto"
    return outcome


def forward_flows(doc: Document) -> list[Element]:
    """Return the flows that lead on. Together they have no circle."""
    back = return_flows(doc)
    return [f for f in doc.process.findall(_PREFIX + "sequenceFlow") if f not in back]


def steps_in_order(doc: Document) -> list[Element]:
    """Return the user tasks of a checked process so that each follows its sources."""
    nodes = {
        node.attrib["id"]: node
        for node in doc.process
        if node.tag not in (_PREFIX + "extensionElements", _PREFIX + "sequenceFlow")
    }
    order: TopologicalSorter[str] = TopologicalSorter({key: () for key in nodes})
    for flow in forward_flows(doc):
        order.add(flow.attrib["targetRef"], flow.attrib["sourceRef"])
    return [
        nodes[key]
        for key in order.static_order()
        if nodes[key].tag == _PREFIX + "userTask"
    ]


def next_steps(doc: Document, step: str) -> set[str]:
    """Return the user tasks reached from a step without passing another one."""
    nodes = {node.get("id", ""): node.tag for node in doc.process}
    flows = forward_flows(doc)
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
        outgoing[source].add(key)
    for flow in forward_flows(doc):
        incoming[flow.attrib["targetRef"]].add(flow.attrib["sourceRef"])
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
            routed = any(OUTCOME in flows[flow].attrib for flow in outgoing[key])
            if len(outgoing[key]) > 1 and default is None and not routed:
                raise doc.error("missing_default", node)
            if default is not None and default not in outgoing[key]:
                raise doc.error("invalid_default", node)
