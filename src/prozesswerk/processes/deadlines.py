"""Read when a step is due from its boundary timer (ADR-0103, ADR-0125)."""

import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from xml.etree.ElementTree import Element
from zoneinfo import ZoneInfo

from .bpmn import BPMN, PW, Document

_B = f"{{{BPMN}}}"
_ZONE = f"{{{PW}}}timeZone"
_DURATION = re.compile(
    r"P(?=.)(?:(\d{1,4})W)?(?:(\d{1,5})D)?(?:T(?=.)(?:(\d{1,5})H)?(?:(\d{1,5})M)?)?"
)
_LOCAL = re.compile(r"[2-9]\d{3}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d)?")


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
    if time.tag == _B + "timeDate":
        if not _LOCAL.fullmatch(text):
            raise ValueError("invalid_deadline")
        assert zone is not None  # Deployment checked this.
        local = datetime.fromisoformat(text).replace(tzinfo=zone)
        due = local.astimezone(UTC)
        if due.astimezone(zone).replace(tzinfo=None) != local.replace(tzinfo=None):
            raise ValueError("invalid_deadline")
        return due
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


def check_deadlines(document: Document) -> None:
    """Accept one timer per step, which informs and does not end the step.

    Raises:
        DefinitionError: A timer is unclear, needs a time zone, or would end its
            step, which is not built yet.
    """
    name = document.process.get(_ZONE)
    seen = set()
    for event in document.process.findall(_B + "boundaryEvent"):
        step = event.attrib["attachedToRef"]
        if step in seen:
            raise document.error("duplicate_deadline", event)
        seen.add(step)
        flows = document.process.findall(_B + "sequenceFlow")
        if event.get("cancelActivity", "true") != "false" or any(
            flow.get("sourceRef") == event.attrib["id"] for flow in flows
        ):
            raise document.error("unsupported_expiry", event)
        (timer,) = event.findall(_B + "timerEventDefinition")
        if len(timer) != 1:
            raise document.error("invalid_deadline", event)
        if name is None and (
            timer[0].tag == _B + "timeDate" or re.search("[WD]", timer[0].text or "")
        ):
            raise document.error("invalid_time_zone", document.process)
        try:
            zone = ZoneInfo(name) if name else None
            _instant(timer[0], zone, datetime(2026, 1, 1, tzinfo=UTC))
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
