"""Read the BPMN envelope and supported graph vocabulary before semantic checks."""

import re
from dataclasses import dataclass
from xml.etree.ElementTree import Element, SubElement, TreeBuilder
from xml.parsers import expat

BPMN = "http://www.omg.org/spec/BPMN/20100524/MODEL"
PW = "https://prozesswerk.example/ns"
# The outcome of a step that a sequence flow is for (ADR-0127).
OUTCOME = f"{{{PW}}}outcome"
BPMNDI = "http://www.omg.org/spec/BPMN/20100524/DI"
DC = "http://www.omg.org/spec/DD/20100524/DC"
DD = "http://www.omg.org/spec/DD/20100524/DI"
# A rule with a number, such as `count(3)` or `percent(60)`.
_COUNTED = re.compile(r"(count|percent)\(([1-9]\d{0,3})\)")
_NODES = {
    "startEvent",
    "endEvent",
    "userTask",
    "serviceTask",
    "parallelGateway",
    "exclusiveGateway",
    "boundaryEvent",
}
_CHILDREN = {
    "": {"definitions"},
    "definitions": {"process"},
    "process": _NODES | {"sequenceFlow", "extensionElements"},
    **{node: {"incoming", "outgoing", "extensionElements"} for node in _NODES},
    "sequenceFlow": {"conditionExpression", "extensionElements"},
    "timerEventDefinition": {"timeDate", "timeDuration"},
}
_CHILDREN["boundaryEvent"].add("timerEventDefinition")
# A modeler writes these. They repeat or draw the graph, so nothing here reads them.
_SKIPPED = {"diagram", "incoming", "outgoing"}


class DefinitionError(ValueError):
    """A stable validation code with a one-based source location.

    `element_id` is the ID of the element or its nearest ancestor that has one.
    """

    def __init__(
        self,
        code: str,
        element: str,
        line: int,
        column: int,
        element_id: str | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.element = element
        self.line = line
        self.column = column
        self.element_id = element_id


@dataclass(frozen=True)
class Document:
    """A parsed process with locations for subsequent deployment checks."""

    process: Element
    lines: dict[Element, int]
    columns: dict[Element, int]
    ids: dict[Element, str | None]

    def error(self, code: str, node: Element) -> DefinitionError:
        """Locate a semantic error at the opening tag of the relevant element."""
        return DefinitionError(
            code,
            node.tag.rpartition("}")[2],
            self.lines[node],
            self.columns[node],
            self.ids[node],
        )


def _expanded(name: str) -> str:
    return "{" + name if "}" in name else name


def parse_bpmn(data: bytes) -> Document:
    """Read one process without DTDs or entity resolution.

    Diagram positions and flow references are left out of the document (ADR-0107).
    This checks XML structure only. It does not authorise execution or validate
    extension semantics, references, forms, expressions or graph connectivity.
    """
    parser = expat.ParserCreate(namespace_separator="}")
    builder = TreeBuilder()
    parents: list[str] = []
    lines: dict[Element, int] = {}
    columns: dict[Element, int] = {}
    ids: dict[Element, str | None] = {}
    nearest_ids: list[str | None] = [None]

    def reject_doctype(*args: object) -> None:
        raise DefinitionError(
            "doctype_forbidden",
            "DOCTYPE",
            parser.CurrentLineNumber,
            parser.CurrentColumnNumber + 1,
        )

    def start(name: str, attrs: dict[str, str]) -> None:
        namespace, _, local = name.rpartition("}")
        parent = parents[-1] if parents else ""
        nearest = (attrs.get("id") if namespace == BPMN else None) or nearest_ids[-1]
        diagram = parent == "diagram" or (
            parent == "definitions" and (namespace, local) == (BPMNDI, "BPMNDiagram")
        )
        if diagram:
            allowed = namespace in (BPMNDI, DC, DD)
        elif parent in ("extensionElements", "pw"):
            allowed = namespace == PW
        else:
            allowed = namespace == BPMN and local in _CHILDREN.get(parent, set())
        if not allowed:
            raise DefinitionError(
                "unsupported_element",
                local,
                parser.CurrentLineNumber,
                parser.CurrentColumnNumber + 1,
                nearest,
            )
        nearest_ids.append(nearest)
        parents.append("diagram" if diagram else "pw" if namespace == PW else local)
        if parents[-1] in _SKIPPED:
            return
        node = builder.start(
            _expanded(name), {_expanded(k): v for k, v in attrs.items()}
        )
        lines[node] = parser.CurrentLineNumber
        columns[node] = parser.CurrentColumnNumber + 1
        ids[node] = nearest

    def end(name: str) -> None:
        nearest_ids.pop()
        if parents.pop() not in _SKIPPED:
            builder.end(_expanded(name))

    def text(data: str) -> None:
        if parents[-1] not in _SKIPPED:
            builder.data(data)

    parser.StartDoctypeDeclHandler = reject_doctype
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = text
    try:
        parser.Parse(data, True)
    except DefinitionError:
        raise
    except (expat.ExpatError, LookupError, ValueError) as error:
        raise DefinitionError(
            "invalid_xml", "", parser.CurrentLineNumber, parser.CurrentColumnNumber + 1
        ) from error
    root = builder.close()
    if len(root) != 1:
        raise DefinitionError("process_count", "definitions", lines[root], 1)
    document = Document(root[0], lines, columns, ids)
    for event in root[0].findall(f"{{{BPMN}}}boundaryEvent"):
        _route_clock(document, event)
    return document


def clock_gateway(step: str) -> str:
    """Return the ID of the choice that the clock of a step adds after it."""
    return f"{step}.clock"


def _route_clock(document: Document, event: Element) -> None:
    """Turn the path from a timer that ends its step into a path by outcome.

    The path from the clock becomes the one for `expired` and the path from the step
    the one for `ok`, behind an exclusive gateway that is not in the file. Everything
    that follows paths then needs to know only outcomes (ADR-0131).
    """
    step, clock = event.get("attachedToRef"), event.get("id")
    if not step or not clock or event.get("cancelActivity", "true") == "false":
        return
    gateway = clock_gateway(step)
    process = document.process
    flows = process.findall(f"{{{BPMN}}}sequenceFlow")
    late = [flow for flow in flows if flow.get("sourceRef") == clock]
    done = [flow for flow in flows if flow.get("sourceRef") == step]
    if (
        not late
        or allows(document, step, "quorum")
        or any(OUTCOME in flow.attrib for flow in late + done)
        or any(node.get("id") == gateway for node in process)
    ):
        return  # Deployment refuses these.
    for outcome, paths in (("ok", done), ("expired", late)):
        for flow in paths:
            flow.set("sourceRef", gateway)
            flow.set(OUTCOME, outcome)
    for tag, attributes in (
        ("exclusiveGateway", {"id": gateway}),
        (
            "sequenceFlow",
            {"id": f"{gateway}.flow", "sourceRef": step, "targetRef": gateway},
        ),
    ):
        node = SubElement(process, f"{{{BPMN}}}{tag}", attributes)
        document.lines[node] = document.lines[event]
        document.columns[node] = document.columns[event]
        document.ids[node] = document.ids[event]


def completion_rule(document: Document, step: str) -> tuple[str, str]:
    """Return the close reason and completion expression of a user task.

    A voting step declares `pw:quorum` and closes as `quorum`. Any other step
    declares `pw:completion`, which defaults to `one`, and closes as `completion`.
    """
    task = next(
        node
        for node in document.process.findall(f"{{{BPMN}}}userTask")
        if node.attrib["id"] == step
    )
    extensions = f"{{{BPMN}}}extensionElements/{{{PW}}}"
    vote = task.find(extensions + "quorum")
    if vote is not None:
        return "quorum", vote.attrib["expr"]
    work = task.find(extensions + "completion")
    return "completion", "one" if work is None else work.attrib["expr"]


def required(expr: str, actors: int) -> int | None:
    """Return how many of the actors a completion or quorum rule needs.

    The result can be more than there are, because a rule is never lowered silently
    (ADR-0017). Returns None if the rule is not supported.
    """
    fixed = {"one": 1, "majority": actors // 2 + 1, "all": actors}
    if expr in fixed:
        return fixed[expr]
    match = _COUNTED.fullmatch(expr)
    if match is None:
        return None
    number = int(match[2])
    if match[1] == "count":
        return number
    return (actors * number + 99) // 100 if number <= 100 else None


def allows(document: Document, step: str, option: str) -> bool:
    """Tell whether a step declares an option such as `pw:veto` (ADR-0040)."""
    return any(
        node.get("id") == step
        and node.find(f"{{{BPMN}}}extensionElements/{{{PW}}}{option}") is not None
        for node in document.process.findall(f"{{{BPMN}}}userTask")
    )


def outcomes(document: Document, step: str) -> list[str]:
    """Return every way a step can end (ADR-0129).

    A vote falls short, `expired`, if someone abstains or closes it too early. Any
    step ends like that if its time runs out (ADR-0131, ADR-0132).
    """
    short = (
        allows(document, step, "note")
        or allows(document, step, "close")
        or any(
            node.get("attachedToRef") == step
            and node.get("cancelActivity", "true") != "false"
            for node in document.process.findall(f"{{{BPMN}}}boundaryEvent")
        )
    )
    blocked = allows(document, step, "veto")
    return ["ok"] + ["veto"] * blocked + ["expired"] * short
