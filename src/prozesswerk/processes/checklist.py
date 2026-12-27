"""Check ordinary, participant-assigned checklists before binding their participants."""

import re
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from xml.etree.ElementTree import Element

from ..config.bundle import BundleConfig
from ..notifications.templates import compile_template
from .bpmn import BPMN, OUTCOME, PW, Document, parse_bpmn, required
from .bundle import Bundle, read_bundle
from .deadlines import check_deadlines
from .forms import (
    PERSON,
    POOL,
    check_dates,
    check_defaults,
    check_links,
    people_problem,
    start_form,
    task_forms,
)
from .graph import forward_flows, validate_graph
from .participants import Participant, declared_participants
from .routes import check_routes
from .webhooks import declared_webhooks

_B = f"{{{BPMN}}}"
_ICON = re.compile(r"[a-z][a-z0-9-]{0,62}")
_P = f"{{{PW}}}"
_EXT = _B + "extensionElements"
# The only child element each Power element may have; others have none.
_CHILD = {
    _P + "participants": _P + "participant",
    _P + "participant": _P + "member",
    _P + "escalation": _P + "assign",
}
_NODE = {"id", "name"}
_XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
_TEXT = {_P + "form", _P + "startForm", _B + "timeDate", _B + "timeDuration"}
_ATTRIBUTES = {
    _B + "definitions": {"id", "name", "targetNamespace"},
    _B + "process": _NODE | {"isExecutable", _P + "timeZone"},
    _B + "startEvent": _NODE,
    _B + "endEvent": _NODE,
    _B + "parallelGateway": _NODE,
    _B + "exclusiveGateway": _NODE,
    _B + "userTask": _NODE,
    _B + "sequenceFlow": _NODE | {"sourceRef", "targetRef", OUTCOME},
    _B + "boundaryEvent": _NODE | {"attachedToRef", "cancelActivity"},
    _B + "timerEventDefinition": {"id"},
    # A modeler adds the type of the text. Only plain text is read.
    _B + "timeDate": {_XSI_TYPE},
    _B + "timeDuration": {_XSI_TYPE},
    _EXT: set[str](),
    _P + "participants": set[str](),
    _P + "participant": {"name", "person", "provider", "group"},
    _P + "member": {"person", "provider"},
    _P + "actor": {"source", "ref", "step", "field"},
    _P + "startRule": {"kind", "ref"},
    _P + "label": {"action", "done"},
    _P + "completion": {"expr"},
    _P + "quorum": {"expr"},
    _P + "form": set[str](),
    _P + "startForm": set[str](),
    _P + "proxy": set[str](),
    _P + "veto": set[str](),
    _P + "note": set[str](),
    _P + "close": {"source", "ref"},
    _P + "escalation": set[str](),
    _P + "assign": {"source", "ref", "within"},
    _P + "input": {"step", "field"},
    _P + "deliverable": {"field", "recipient"},
    _P + "webhook": {"name", "events"},
    _P + "icon": {"name"},
}


@dataclass(frozen=True)
class Checklist:
    """A checked bundle with unbound participants and forms keyed by task ID."""

    document: Document
    participants: Mapping[str, Participant]
    forms: dict[str, dict[str, object]]
    bundle: Bundle
    key: str
    webhooks: Mapping[str, tuple[str, ...]]


def _check_start_form(
    doc: Document,
    form: tuple[Element, dict[str, object]] | None,
    participants: Mapping[str, Participant],
) -> None:
    """Check people fields, and allow `first_participant` only before a user task.

    Raises:
        DefinitionError: The start form offers an undeclared or unusable actor.
    """
    if form is None:
        return
    node, schema = form
    problem = people_problem(schema, participants)
    if problem:
        raise doc.error(problem, node)
    properties = schema.get("properties")
    first = (
        properties.get("first_participant") if isinstance(properties, dict) else None
    )
    if first is None:
        return
    start = doc.process.find(_B + "startEvent")
    assert start is not None
    (flow,) = (
        flow
        for flow in doc.process.findall(_B + "sequenceFlow")
        if flow.get("sourceRef") == start.get("id")
    )
    targets = doc.process.findall(_B + "userTask")
    entry = next(
        (task for task in targets if task.get("id") == flow.get("targetRef")), None
    )
    actor = entry.find(f"{_EXT}/{_P}actor") if entry is not None else None
    first_step = actor is not None and actor.get("source") == "participant"
    choices = first.get("enum") if isinstance(first, dict) else None
    if (
        not isinstance(first, dict)
        or first.get("type") != "string"
        or not isinstance(choices, list)
        or not choices
        or not all(
            isinstance(choice, str) and choice in participants for choice in choices
        )
        or not first_step
    ):
        raise doc.error("invalid_start_form", node)


def _upstream(predecessors: Mapping[str, set[str]], task: str) -> set[str]:
    """Return every step that can run before `task`."""
    found: set[str] = set()
    pending = set(predecessors[task])
    while pending:
        parent = pending.pop()
        found.add(parent)
        pending.update(predecessors[parent] - found)
    return found


def _check_field_actor(
    doc: Document,
    child: Element,
    forms: Mapping[str, Mapping[str, object]],
    upstream: set[str],
) -> None:
    """Allow a field actor only for a required people field of an earlier form.

    `forms` includes the start form, under the start event's ID (ADR-0110).

    Raises:
        DefinitionError: The field is not a required pool or lead of an earlier form.
    """
    step, field = child.get("step", ""), child.get("field", "")
    schema = forms.get(step, {})
    properties = schema.get("properties")
    prop = properties.get(field) if isinstance(properties, dict) else None
    required = schema.get("required")
    if (
        step not in upstream
        or not isinstance(prop, dict)
        or not (POOL in prop or PERSON in prop)
        or not isinstance(required, list)
        or field not in required
    ):
        raise doc.error("invalid_actor", child)


def check_bundle(raw: bytes) -> Checklist:
    """Check a checklist ZIP without resolving people or groups in the database.

    Raises:
        BundleError: The archive fails a path, format or size check.
        DefinitionError: The process is invalid or outside the checklist subset.
        TemplateError: A template is invalid or uses an undeclared placeholder.
    """
    bundle = read_bundle(raw, BundleConfig())
    doc = parse_bpmn(bundle.files["process.bpmn"])
    process = doc.process
    key = process.get("id", "")
    if not key.strip():
        raise doc.error("missing_id", process)
    if process.get("isExecutable", "true") != "true":
        raise doc.error("not_executable", process)
    validate_graph(doc)
    participants = declared_participants(doc)
    webhooks = declared_webhooks(doc)
    forms = task_forms(doc)
    kickoff = start_form(doc)
    (start,) = process.findall(_B + "startEvent")
    # Later steps may use the start form as if the start event were a step.
    sources = forms | ({start.attrib["id"]: kickoff[1]} if kickoff else {})

    check_dates(doc, sources)
    check_deadlines(doc, participants)
    check_links(doc, sources)
    check_defaults(doc, sources)
    for node in doc.lines:
        if node.tag not in _ATTRIBUTES or node.attrib.keys() - _ATTRIBUTES[node.tag]:
            raise doc.error("unsupported_element", node)
        if (node.tag not in _TEXT and (node.text or "").strip()) or (
            node.tail or ""
        ).strip():
            raise doc.error("unexpected_text", node)
        if node.tag.startswith(_P) and any(
            child.tag != _CHILD.get(node.tag) for child in node
        ):
            raise doc.error("unsupported_element", node)

    flows = forward_flows(doc)
    outgoing = Counter(flow.attrib["sourceRef"] for flow in flows)
    incoming = Counter(flow.attrib["targetRef"] for flow in flows)
    predecessors: dict[str, set[str]] = defaultdict(set)
    for flow in flows:
        predecessors[flow.attrib["targetRef"]].add(flow.attrib["sourceRef"])
    for node in (process, *process):
        if node.tag in (_B + "startEvent", _B + "userTask") and (
            outgoing[node.attrib["id"]] != 1 or incoming[node.attrib["id"]] > 1
        ):
            raise doc.error("invalid_checklist_flow", node)
        extensions = node.findall(_EXT)
        if not extensions:
            continue
        if len(extensions) != 1 or node.tag not in (
            _B + "process",
            _B + "startEvent",
            _B + "userTask",
            _B + "boundaryEvent",
        ):
            raise doc.error("unsupported_extensions", node)
        allowed = (
            {"participants", "startRule", "webhook", "icon"}
            if node is process
            else {"startForm"}
            if node.tag == _B + "startEvent"
            else {"escalation"}
            if node.tag == _B + "boundaryEvent"
            else {
                "actor",
                "label",
                "completion",
                "quorum",
                "form",
                "input",
                "deliverable",
                "proxy",
                "veto",
                "note",
                "close",
            }
        )
        if (
            node.find(f"{_EXT}/{_P}quorum") is not None
            and node.find(f"{_EXT}/{_P}completion") is not None
        ):
            raise doc.error("conflicting_completion", node)
        seen: set[tuple[str, str, str]] = set()
        for child in extensions[0]:
            name = child.tag.removeprefix(_P)
            if name not in allowed:
                raise doc.error("unsupported_extension", child)
            if name in ("input", "deliverable"):
                task = node.attrib["id"]
                field = child.get("field")
                if name == "input":
                    source = child.get("step", "")
                    if source not in _upstream(predecessors, task):
                        raise doc.error("invalid_input", child)
                    target = source
                else:
                    source = task
                    target = child.get("recipient", "")
                    if target == "starter" and target in participants:
                        raise doc.error("invalid_deliverable", child)
                    if target != "starter" and target not in participants:
                        raise doc.error("invalid_deliverable", child)
                properties = sources.get(source, {}).get("properties")
                if (
                    not field
                    or not isinstance(properties, dict)
                    or field not in properties
                ):
                    raise doc.error(f"invalid_{name}", child)
                grant = (name, target, field)
                if grant in seen:
                    raise doc.error(f"duplicate_{name}", child)
                seen.add(grant)
                continue
            if name == "icon" and _ICON.fullmatch(child.get("name", "")) is None:
                raise doc.error("invalid_icon", child)
            if name == "webhook":
                continue
            allowed.remove(name)
            if (
                name in ("completion", "quorum")
                and required(child.get("expr", ""), 1) is None
            ):
                raise doc.error(f"unsupported_{name}", child)
            if name == "close" and (
                dict(child.attrib) != {"source": "starter"}
                and (
                    child.attrib.keys() != {"source", "ref"}
                    or child.get("source") != "participant"
                    or child.get("ref") not in participants
                )
            ):
                raise doc.error("invalid_close", child)
            if name == "actor":
                source = child.get("source")
                if source == "field":
                    _check_field_actor(
                        doc,
                        child,
                        sources,
                        _upstream(predecessors, node.attrib["id"]),
                    )
                elif source not in ("participant", "starter"):
                    raise doc.error("unsupported_actor", child)

    ways = check_routes(doc)
    for task in process.findall(_B + "userTask"):
        actor = task.find(f"{_EXT}/{_P}actor[@source='field']")
        if actor is not None and actor.attrib["step"] != start.attrib["id"]:
            # On every way to this step, the form must have been filled in.
            named = (actor.attrib["step"], "ok")
            before = [way.opened.get(task.attrib["id"], {named}) for way in ways]
            if any(named not in done for done in before):
                raise doc.error("invalid_actor", actor)
        problem = people_problem(forms.get(task.attrib["id"], {}), participants)
        if problem:
            raise doc.error(problem, task)
    _check_start_form(doc, kickoff, participants)
    rule = process.find(f"{_EXT}/{_P}startRule")
    if rule is None:
        raise doc.error("missing_start_rule", process)
    participant = participants.get(rule.get("ref", ""))
    if participant is None or rule.get("kind") != participant.kind:
        raise doc.error("invalid_start_rule", rule)
    for path, content in bundle.files.items():
        if path.startswith("templates/"):
            compile_template(path, content, set())
    return Checklist(doc, participants, forms, bundle, key, webhooks)
