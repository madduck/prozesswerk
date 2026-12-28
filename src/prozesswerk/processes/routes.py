"""Follow the ways through a process, depending on how its steps end (ADR-0127)."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from xml.etree.ElementTree import Element

from ..db.runs import Task
from .bpmn import BPMN, OUTCOME, Document, allows, completion_rule, outcomes
from .graph import forward_flows, next_steps, path_for, return_flows

_B = f"{{{BPMN}}}"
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


def settle(
    rule: str,
    needed: int,
    tasks: Iterable[Task],
    *,
    closing: bool | None = None,
    late: bool = False,
) -> tuple[str, str] | None:
    """Return why and how a step ends after these submissions, or None if it goes on.

    It ends when enough actors count, or when nobody is left to answer (ADR-0040).
    `closing` is set for a vote that a named person closes, and true once they do
    (ADR-0129). `late` ends any step with the answers there are, because its time is
    over (ADR-0131, ADR-0132).
    """
    tasks = list(tasks)
    votes = Counter(task.choice for task in tasks if task.status == "submitted")
    reached = votes["count"] >= needed
    outcome = "veto" if votes["veto"] else "ok" if reached else "expired"
    if late:
        return "deadline", outcome
    if closing is not None:
        return ("manual_close", outcome) if closing else None
    if not reached and any(task.status == "waiting" for task in tasks):
        return None
    return rule if reached else "answered", outcome


def _returns(document: Document) -> dict[tuple[str, str], str]:
    """Map each step and outcome that sends the run back to where it goes."""
    before = {
        flow.attrib["targetRef"]: flow.attrib["sourceRef"]
        for flow in document.process.findall(_B + "sequenceFlow")
    }
    return {
        (before[flow.attrib["sourceRef"]], flow.attrib[OUTCOME]): flow.attrib[
            "targetRef"
        ]
        for flow in return_flows(document)
    }


def sends_back(document: Document, step: str, outcome: str) -> str | None:
    """Return the step that this outcome of a step sends the run back to, if any."""
    return _returns(document).get((step, path_for(document, step, outcome)))


def led_to(document: Document) -> dict[str, dict[str, set[str]]]:
    """Map each step and outcome without approval to the steps directly after it."""
    flows = forward_flows(document)
    before = {flow.attrib["targetRef"]: flow.attrib["sourceRef"] for flow in flows}
    steps = {t.attrib["id"] for t in document.process.findall(_B + "userTask")}
    led: dict[str, dict[str, set[str]]] = defaultdict(dict)
    for flow in flows:
        if OUTCOME not in flow.attrib:
            continue
        step, target = before[flow.attrib["sourceRef"]], flow.attrib["targetRef"]
        for outcome in ("veto", "expired"):
            if path_for(document, step, outcome) == flow.attrib[OUTCOME]:
                led[step][outcome] = (
                    {target} if target in steps else next_steps(document, target)
                )
    return led


class _Net:
    """The parts of a process that every way through it needs."""

    def __init__(self, document: Document) -> None:
        self.document = document
        self.nodes = {node.get("id", ""): node for node in document.process}
        self.leaving: dict[str, list[Element]] = defaultdict(list)
        self.entering: Counter[str] = Counter()
        for flow in forward_flows(document):
            self.leaving[flow.attrib["sourceRef"]].append(flow)
            self.entering[flow.attrib["targetRef"]] += 1
        self.returns = _returns(document)
        # Only outcomes with a path of their own make a difference.
        self.paths = {
            key: sorted({path_for(document, key, o) for o in outcomes(document, key)})
            for key, node in self.nodes.items()
            if node.tag == _B + "userTask"
        }
        start = document.process.find(_B + "startEvent")
        assert start is not None
        self.start = start.attrib["id"]


def routes(document: Document, decided: Mapping[str, str] | None = None) -> list[Route]:
    """Return every way through a process whose outcomes are checked.

    `decided` has the outcomes that are known already.

    Raises:
        DefinitionError: A step could open twice, a join could wait for ever, or
            there are too many ways.
    """
    net = _Net(document)
    found: list[Route] = []
    pending = [
        {step: path_for(document, step, how) for step, how in (decided or {}).items()}
    ]
    while pending:
        known = pending.pop()
        route = _follow(net, known)
        if isinstance(route, str):
            pending.extend({**known, route: path} for path in net.paths[route])
        else:
            found.append(route)
        if len(found) + len(pending) > _LIMIT:
            raise document.error("too_many_routes", document.process)
    return found


def _follow(net: _Net, known: Mapping[str, str]) -> Route | str:
    """Follow one way, or return the step whose outcome decides how it goes on."""
    nodes, leaving, entering = net.nodes, net.leaving, net.entering
    route = Route()
    arrived: dict[str, list[Done]] = defaultdict(list)
    last: dict[str, str] = {}
    moving: list[tuple[str, Done]] = [(net.start, frozenset())]
    while moving:
        key, done = moving.pop()
        node = nodes[key]
        arrived[key].append(done)
        if node.tag == _B + "parallelGateway":
            if len(arrived[key]) < entering[key]:
                continue
            done = frozenset().union(*arrived[key])
        elif node.tag != _B + "endEvent" and len(arrived[key]) > 1:
            raise net.document.error("repeated_step", node)
        outcome = None
        if node.tag == _B + "userTask":
            route.opened[key] = done
            if len(net.paths[key]) > 1 and key not in known:
                return key
            result = known.get(key, "ok")
            done |= {(key, result)}
            for flow in leaving[key]:
                last[flow.attrib["targetRef"]] = key
            if target := net.returns.get((key, result)):
                route.back = (key, target)
                return route
        elif any(OUTCOME in flow.attrib for flow in leaving[key]):
            outcome = known[last[key]]
        moving.extend(
            (flow.attrib["targetRef"], done)
            for flow in leaving[key]
            if outcome is None or flow.attrib[OUTCOME] == outcome
        )
    for key, tokens in arrived.items():
        if nodes[key].tag == _B + "parallelGateway" and len(tokens) < entering[key]:
            raise net.document.error("stuck_join", nodes[key])
    return route


def _check_outcomes(document: Document) -> None:
    """Require a path for each outcome of a step, and only for those.

    Raises:
        DefinitionError: An outcome has no path, or a path has no such outcome.
    """
    flows = document.process.findall(_B + "sequenceFlow")
    for task in document.process.findall(_B + "userTask"):
        key = task.attrib["id"]
        for option in ("veto", "note", "close"):
            if (
                allows(document, key, option)
                and completion_rule(document, key)[0] != "quorum"
            ):
                raise document.error(f"invalid_{option}", task)
        possible = outcomes(document, key)
        if possible == ["ok"]:
            continue
        following = [f.attrib["targetRef"] for f in flows if f.get("sourceRef") == key]
        routed = sorted(
            f.get(OUTCOME, "") for f in flows if f.get("sourceRef") in following
        )
        needed = sorted({path_for(document, key, outcome) for outcome in possible})
        if len(following) != 1 or routed != needed:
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
            or outcomes(document, before[0]) == ["ok"]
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
        # A vote may also start again itself.
        if target not in {step} | {done for done, _ in route.opened[step]}:
            raise document.error("invalid_return", back[target])
    return found
