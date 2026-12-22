"""Read the webhooks a process declares, and the run events each one receives."""

import re

from ..db.runs import RUN_EVENT_TYPES
from .bpmn import BPMN, PW, Document

_NAME = re.compile(r"[a-z][a-z0-9-]{0,62}")
_EXTENSION = f"{{{BPMN}}}extensionElements/{{{PW}}}webhook"


def declared_webhooks(doc: Document) -> dict[str, tuple[str, ...]]:
    """Return each declared webhook name with its event types, in declaration order.

    A declaration is `<pw:webhook name="…" events="RunStarted TaskSubmitted"/>`
    under the process's extension elements. Names are unique within a process.

    Raises:
        DefinitionError: A name, event type or repeated name is invalid.
    """
    declared: dict[str, tuple[str, ...]] = {}
    for node in doc.process.findall(_EXTENSION):
        name = node.get("name", "")
        events = tuple(node.get("events", "").split())
        if (
            _NAME.fullmatch(name) is None
            or not events
            or len(set(events)) != len(events)
            or not set(events) <= set(RUN_EVENT_TYPES)
        ):
            raise doc.error("invalid_webhook", node)
        if name in declared:
            raise doc.error("duplicate_webhook", node)
        declared[name] = events
    return declared
