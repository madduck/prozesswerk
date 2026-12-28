"""Read when a step is due, and what happens then, from its boundary timer.

A due date may only inform (ADR-0125), or have escalation strategies (ADR-0131).
"""

import re
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from xml.etree.ElementTree import Element
from zoneinfo import ZoneInfo

from ..db.runs import Activation
from .bpmn import BPMN, PW, Document, allows, clock_gateway

_B = f"{{{BPMN}}}"
_ZONE = f"{{{PW}}}timeZone"
_ASSIGN = f"{_B}extensionElements/{{{PW}}}escalation/{{{PW}}}assign"
_DURATION = re.compile(
    r"P(?=.)(?:(\d{1,4})W)?(?:(\d{1,5})D)?(?:T(?=.)(?:(\d{1,5})H)?(?:(\d{1,5})M)?)?"
)
_LOCAL = re.compile(r"[2-9]\d{3}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d)?")


@dataclass(frozen=True)
class Handover:
    """The strategy that gives a step to other people, with a due date of its own."""

    source: str
    participant: str | None
    within: str


def _timers(document: Document) -> Iterator[tuple[str, Element, Element]]:
    """Yield the step, the boundary event and the time of each timer."""
    for event in document.process.findall(_B + "boundaryEvent"):
        for time in event.findall(_B + "timerEventDefinition/*"):
            yield event.attrib["attachedToRef"], event, time


def timed_steps(document: Document) -> set[str]:
    """Return the steps that have a due date."""
    return {step for step, _, _ in _timers(document)}


def _instant(time: Element, zone: ZoneInfo | None, at: datetime) -> datetime:
    """Return when a step that opens at ``at`` is due.

    Weeks and days keep the time of day in the process's zone, also when the clocks
    change in between. Hours and minutes are exact.

    Raises:
        ValueError: The text is not a supported time, or the clocks skip it.
    """
    text = (time.text or "").strip()
    if time.tag != _B + "timeDate":
        return _later(text, zone, at)
    if not _LOCAL.fullmatch(text):
        raise ValueError("invalid_deadline")
    assert zone is not None  # Deployment checked this.
    local = datetime.fromisoformat(text).replace(tzinfo=zone)
    due = local.astimezone(UTC)
    if due.astimezone(zone).replace(tzinfo=None) != local.replace(tzinfo=None):
        raise ValueError("invalid_deadline")
    return due


def _later(text: str, zone: ZoneInfo | None, at: datetime) -> datetime:
    """Add a duration to a time, as `_instant` says."""
    match = _DURATION.fullmatch(text)
    if match is None:
        raise ValueError("invalid_deadline")
    weeks, days, hours, minutes = (int(part or 0) for part in match.groups())
    exact = timedelta(hours=hours, minutes=minutes)
    calendar = timedelta(weeks=weeks, days=days)
    if not calendar + exact:
        raise ValueError("invalid_deadline")
    if calendar:
        assert zone is not None  # Deployment checked this.
        at = at.astimezone(zone) + calendar
    return at.astimezone(UTC) + exact


def strategies(document: Document, step: str) -> list[Handover | None]:
    """Return what happens each time a step's due date passes, in order.

    None ends the step. That can only come last. An empty list means that the due
    date only informs.
    """
    for event in document.process.findall(_B + "boundaryEvent"):
        if event.get("attachedToRef") == step:
            found: list[Handover | None] = [
                Handover(node.attrib["source"], node.get("ref"), node.attrib["within"])
                for node in event.findall(_ASSIGN)
            ]
            ends = event.get("cancelActivity", "true") != "false"
            return found + [None] * ends
    return []


def handed_to(document: Document) -> set[str]:
    """Return the participants that nothing names but a handover."""
    named: dict[bool, set[str | None]] = {True: set(), False: set()}
    for node in document.process.iter():
        if node.tag.startswith(f"{{{PW}}}"):
            handover = node.tag == f"{{{PW}}}assign"
            named[handover] |= {node.get("ref"), node.get("recipient")}
    return {name for name in named[True] - named[False] if name is not None}


def handed_over_at(document: Document, handover: Handover, at: datetime) -> datetime:
    """Return when a step that is handed over at ``at`` is due again."""
    name = document.process.get(_ZONE)
    return _later(handover.within, ZoneInfo(name) if name else None, at)


def next_strategy(
    document: Document,
    step: str,
    position: int | None,
    deadline: datetime | None,
    at: datetime,
) -> int | None:
    """Return the strategy that waits for the due date of a step that opens now.

    A step whose time has passed already does not end by itself, because nobody
    could still do it (ADR-0131).
    """
    if position is None or deadline is None:
        return None
    ends = strategies(document, step)[position] is None
    return None if ends and deadline <= at else position


def past_due(activation: Activation, at: datetime) -> bool:
    """Tell whether a strategy applies to a step now, so it takes no more answers."""
    return (
        activation.escalation is not None
        and activation.deadline_at is not None
        and activation.deadline_at <= at
    )


def opens_late(position: int | None, deadline: datetime | None, at: datetime) -> bool:
    """Tell whether a handover is due as soon as a step opens."""
    return position is not None and deadline is not None and deadline <= at


def standing(
    document: Document, step: str, earlier: Iterable[Activation]
) -> tuple[Activation | None, int | None]:
    """Return the opening that a step continues, if any, and its next strategy.

    A strategy that has applied does not apply again.
    """
    before = [a for a in earlier if a.step_id == step]
    if not before:
        return None, 0 if strategies(document, step) else None
    last = max(before, key=lambda a: a.reverted_seq or 0)
    return last, None if last.close_reason == "deadline" else last.escalation


def wait_again(
    document: Document, restored: Iterable[Activation], at: datetime
) -> None:
    """Treat steps that wait again after an undone revert as if they opened now."""
    for activation in restored:
        if activation.status == "open":
            deadline = activation.deadline_at
            activation.escalation = next_strategy(
                document, activation.step_id, activation.escalation, deadline, at
            )
            activation.opened_late = opens_late(activation.escalation, deadline, at)


def _check_strategies(
    document: Document, event: Element, participants: Collection[str]
) -> None:
    """Check what happens when the time of one timer has passed.

    Raises:
        DefinitionError: A strategy is unclear, or the path from the clock does not
            match whether the timer ends its step. A vote has its own paths, so its
            timer has none, and nobody else can take it over (ADR-0132).
    """
    step = event.attrib["attachedToRef"]
    if event.get("cancelActivity", "true") not in ("true", "false"):
        raise document.error("invalid_escalation", event)
    nodes = event.findall(_ASSIGN)
    ends = event.get("cancelActivity", "true") != "false"
    sources = [
        flow.get("sourceRef") for flow in document.process.findall(_B + "sequenceFlow")
    ]
    leads_on = event.attrib["id"] in sources
    vote = allows(document, step, "quorum")
    routed = clock_gateway(step) in sources
    if leads_on or (bool(nodes) if vote else ends != routed):
        raise document.error("invalid_escalation", event)
    for node in nodes:
        source, ref = node.get("source"), node.get("ref")
        if (
            node.attrib.keys() - {"ref"} != {"source", "within"}
            or source not in ("starter", "participant")
            or (source == "participant") != (ref is not None)
            or (ref is not None and ref not in participants)
        ):
            raise document.error("invalid_escalation", node)


def check_deadlines(document: Document, participants: Collection[str] = ()) -> None:
    """Accept one timer per step, with clear times and strategies.

    Raises:
        DefinitionError: A timer or strategy is unclear, or needs a time zone.
    """
    name = document.process.get(_ZONE)
    seen = set()
    for event in document.process.findall(_B + "boundaryEvent"):
        step = event.attrib["attachedToRef"]
        if step in seen:
            raise document.error("duplicate_deadline", event)
        seen.add(step)
        _check_strategies(document, event, participants)
        (timer,) = event.findall(_B + "timerEventDefinition")
        if len(timer) != 1:
            raise document.error("invalid_deadline", event)
        durations = [node.attrib["within"] for node in event.findall(_ASSIGN)]
        if name is None and (
            timer[0].tag == _B + "timeDate"
            or re.search("[WD]", " ".join([timer[0].text or "", *durations]))
        ):
            raise document.error("invalid_time_zone", document.process)
        try:
            zone = ZoneInfo(name) if name else None
            at = datetime(2026, 1, 1, tzinfo=UTC)
            _instant(timer[0], zone, at)
            for text in durations:
                _later(text, zone, at)
        except (ValueError, OverflowError) as error:
            raise document.error("invalid_deadline", event) from error


def due_at(document: Document, step: str, at: datetime) -> datetime | None:
    """Return when a step that opens at ``at`` is due, if its definition says so."""
    name = document.process.get(_ZONE)
    zone = ZoneInfo(name) if name else None
    for timed, _, time in _timers(document):
        if timed == step:
            return _instant(time, zone, at)
    return None
