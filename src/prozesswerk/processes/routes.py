"""Follow the ways through a process, depending on how its steps end (ADR-0127)."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from ..db.runs import Task
from .bpmn import BPMN, OUTCOME, Document, can_block, completion_rule
from .graph import forward_flows, return_flows

_B = f"{{{BPMN}}}"
_OUTCOMES = ["ok", "veto"]
# More than six votes that do not depend on each other are refused.
_LIMIT = 64

Done = frozenset[tuple[str, str]]


@dataclass
class Route:
    """One way through a process.

    `opened` has each step on it, with the steps and outcomes before it. `back` is
    set if the route ends where a step sends the run back: that step and its target.
    """

    opened: dict[str, Done] = field(default_factory=dict)
    back: tuple[str, str] | None = None


def settle(rule: str, needed: int, tasks: Iterable[Task]) -> tuple[str, str] | None:
    """Return why and how a step ends after these submissions, or None if it goes on.

    It ends when enough actors count, or when nobody is left to answer (ADR-0040).
    """
    votes = Counter(task.choice for task in tasks if task.status == "submitted")
    reached = votes["count"] >= needed
    if not reached and any(task.status == "waiting" for task in tasks):
        return None
    return rule if reached else "answered", "veto" if votes["veto"] else "ok"


def sends_back(document: Document, step: str, outcome: str) -> str | None:
    """Return the step that this outcome of a step sends the run back to, if any."""
    gateway = {
        flow.attrib["sourceRef"]: flow.attrib["targetRef"]
        for flow in document.process.findall(_B + "sequenceFlow")
    }[step]
    for flow in return_flows(document):
        if (flow.attrib["sourceRef"], flow.attrib[OUTCOME]) == (gateway, outcome):
            return flow.attrib["targetRef"]
    return None


def routes(document: Document, decided: Mapping[str, str] | None = None) -> list[Route]:
    """Return every way through a process whose outcomes are checked.

    `decided` has the outcomes that are known already.

    Raises:
        DefinitionError: A step could open twice, a join could wait for ever, or
            there are too many ways.
    """
    found: list[Route] = []
    pending = [dict(decided or {})]
    while pending:
        outcomes = pending.pop()
        route = _follow(document, outcomes)
        if isinstance(route, str):
            pending.extend({**outcomes, route: outcome} for outcome in _OUTCOMES)
        else:
            found.append(route)
        if len(found) + len(pending) > _LIMIT:
            raise document.error("too_many_routes", document.process)
    return found


def _follow(document: Document, outcomes: Mapping[str, str]) -> Route | str:
    """Follow one way, or return the step whose outcome decides how it goes on."""
    nodes = {node.get("id", ""): node for node in document.process}
    leaving = defaultdict(list)
    entering: Counter[str] = Counter()
    for flow in forward_flows(document):
        leaving[flow.attrib["sourceRef"]].append(flow)
        entering[flow.attrib["targetRef"]] += 1
    route = Route()
    arrived: dict[str, list[Done]] = defaultdict(list)
    last: dict[str, str] = {}
    start = document.process.find(_B + "startEvent")
    assert start is not None
    moving: list[tuple[str, Done]] = [(start.attrib["id"], frozenset())]
    while moving:
        key, done = moving.pop()
        node = nodes[key]
        arrived[key].append(done)
        if node.tag == _B + "parallelGateway":
            if len(arrived[key]) < entering[key]:
                continue
            done = frozenset().union(*arrived[key])
        elif node.tag != _B + "endEvent" and len(arrived[key]) > 1:
            raise document.error("repeated_step", node)
        outcome = None
        if node.tag == _B + "userTask":
            route.opened[key] = done
            if can_block(document, key) and key not in outcomes:
                return key
            result = outcomes.get(key, "ok")
            done |= {(key, result)}
            for flow in leaving[key]:
                last[flow.attrib["targetRef"]] = key
            if target := sends_back(document, key, result):
                route.back = (key, target)
                return route
        elif any(OUTCOME in flow.attrib for flow in leaving[key]):
            outcome = outcomes[last[key]]
        moving.extend(
            (flow.attrib["targetRef"], done)
            for flow in leaving[key]
            if outcome is None or flow.attrib[OUTCOME] == outcome
        )
    for key, tokens in arrived.items():
        if nodes[key].tag == _B + "parallelGateway" and len(tokens) < entering[key]:
            raise document.error("stuck_join", nodes[key])
    return route


def _check_outcomes(document: Document) -> None:
    """Require a path for each outcome of a step, and only for those.

    Raises:
        DefinitionError: An outcome has no path, or a path has no such outcome.
    """
    flows = document.process.findall(_B + "sequenceFlow")
    for task in document.process.findall(_B + "userTask"):
        key = task.attrib["id"]
        if not can_block(document, key):
            continue
        if completion_rule(document, key)[0] != "quorum":
            raise document.error("invalid_veto", task)
        (following,) = [
            f.attrib["targetRef"] for f in flows if f.get("sourceRef") == key
        ]
        routed = sorted(
            f.get(OUTCOME, "") for f in flows if f.get("sourceRef") == following
        )
        if routed != _OUTCOMES:
            raise document.error("unrouted_outcome", task)
    gateways = {
        node.attrib["id"] for node in document.process.findall(_B + "exclusiveGateway")
    }
    for flow in flows:
        if OUTCOME not in flow.attrib:
            continue
        gateway = flow.attrib["sourceRef"]
        before = [f.attrib["sourceRef"] for f in flows if f.get("targetRef") == gateway]
        if (
            gateway not in gateways
            or len(before) != 1
            or not can_block(document, before[0])
        ):
            raise document.error("invalid_outcome", flow)


def check_routes(document: Document) -> list[Route]:
    """Check every way through a process, and return them all.

    Raises:
        DefinitionError: An outcome is not routed, a way gets stuck or repeats a
            step, or a step sends the run back to one that may not be done.
    """
    _check_outcomes(document)
    found = routes(document)
    back = {flow.attrib["targetRef"]: flow for flow in return_flows(document)}
    for route in found:
        if route.back is None:
            continue
        step, target = route.back
        if target not in {done for done, _ in route.opened[step]}:
            raise document.error("invalid_return", back[target])
    return found
