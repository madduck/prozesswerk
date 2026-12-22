"""Read the webhooks a process declares, and the run events each one receives."""

import re
from datetime import datetime

from sqlmodel import Session, select

from ..db.definitions import Definition, DefinitionDeclaredWebhook
from ..db.notifications import Notification, WebhookBinding
from ..db.runs import RUN_EVENT_TYPES, Run
from ..queue.jobs import enqueue_delivery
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


def record_outbox(db: Session, run: Run, kind: str, at: datetime) -> None:
    """Write one outbox row per declared webhook that receives this event.

    Runs in the event's transaction. A bound webhook also queues its delivery in
    that transaction. An unbound one records `unbound`, so the gap stays visible
    (ADR-0049).
    """
    with db.no_autoflush:
        declared = [
            hook
            for hook in db.exec(
                select(DefinitionDeclaredWebhook).where(
                    DefinitionDeclaredWebhook.definition_id == run.definition_id
                )
            )
            if kind in hook.event_types
        ]
        if not declared:
            return
        process = db.get_one(Definition, run.definition_id).name
        for hook in declared:
            binding = db.get(WebhookBinding, (process, hook.name))
            row = Notification(
                channel="webhook",
                run_id=run.id,
                event_seq=run.head_seq,
                process_name=process,
                webhook_name=hook.name,
                reason=None if binding else "unbound",
                status="pending" if binding else "failed",
                attempts=0,
                created_at=at,
            )
            db.add(row)
            if binding is not None:
                enqueue_delivery(db, row.id)
