"""Read the webhooks a process declares, and the run events each one receives."""

import re
from datetime import datetime

from sqlmodel import Session, select

from ..db.definitions import Definition, DefinitionDeclaredWebhook
from ..db.notifications import Notification, usable_webhook
from ..db.runs import RUN_EVENT_TYPES, STEP_EVENT_TYPES, Run
from ..queue.jobs import enqueue_delivery
from .bpmn import BPMN, PW, Document

_NAME = re.compile(r"[a-z][a-z0-9-]{0,62}")
_EXTENSION = f"{{{BPMN}}}extensionElements/{{{PW}}}webhook"


def declared_webhooks(doc: Document) -> dict[str, tuple[str, ...]]:
    """Return each declared webhook name with its event types, in declaration order.

    A declaration is `<pw:webhook name="…" events="RunStarted TaskSubmitted"/>`
    under the process's extension elements. Names are unique within a process. An
    entry such as `StepCompleted::draft` selects one step (ADR-0112).

    Raises:
        DefinitionError: A name, event type, step or repeated name is invalid.
    """
    steps = {task.get("id") for task in doc.process.findall(f"{{{BPMN}}}userTask")}
    declared: dict[str, tuple[str, ...]] = {}
    for node in doc.process.findall(_EXTENSION):
        name = node.get("name", "")
        events = tuple(node.get("events", "").split())
        plain = {event for event in events if "::" not in event}
        filtered = [event.split("::", 1) for event in events if "::" in event]
        if (
            _NAME.fullmatch(name) is None
            or not events
            or len(set(events)) != len(events)
            or not plain <= set(RUN_EVENT_TYPES)
            or not {kind for kind, _ in filtered} <= set(STEP_EVENT_TYPES) - plain
        ):
            raise doc.error("invalid_webhook", node)
        if any(step not in steps for _, step in filtered):
            raise doc.error("unknown_webhook_step", node)
        if name in declared:
            raise doc.error("duplicate_webhook", node)
        declared[name] = events
    return declared


def record_outbox(db: Session, run: Run, kind: str, step: object, at: datetime) -> None:
    """Write one outbox row per declared webhook that receives this event.

    `step` is the step the event names, or None. Runs in the event's transaction.
    A webhook that exists also queues its delivery in that transaction. Any other
    name records `unbound`, so the gap stays visible (ADR-0112).
    """
    with db.no_autoflush:
        declared = [
            hook
            for hook in db.exec(
                select(DefinitionDeclaredWebhook).where(
                    DefinitionDeclaredWebhook.definition_id == run.definition_id
                )
            )
            if kind in hook.event_types or f"{kind}::{step}" in hook.event_types
        ]
        if not declared:
            return
        process = db.get_one(Definition, run.definition_id).name
        for hook in declared:
            webhook = usable_webhook(db, process, hook.name)
            row = Notification(
                channel="webhook",
                run_id=run.id,
                event_seq=run.head_seq,
                process_name=process,
                webhook_name=hook.name,
                reason=None if webhook else "unbound",
                status="pending" if webhook else "failed",
                attempts=0,
                created_at=at,
            )
            db.add(row)
            if webhook is not None:
                enqueue_delivery(db, row.id)
