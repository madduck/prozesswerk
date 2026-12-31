"""Read only submissions granted by the pinned definition and current work."""

import logging
from collections import defaultdict
from uuid import UUID

from sqlalchemy import Engine, tuple_
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, col, select

from .. import schemas
from ..db.definitions import DefinitionAsset
from ..db.runs import Activation, DataRecord, Run, Task
from .bpmn import BPMN, PW, parse_bpmn
from .execution import active_members
from .forms import link_fields, start_form, task_forms
from .queries import visible

logger = logging.getLogger(__name__)


class ReaderUnavailable(Exception):
    """The deployment has no separate reader for submitted values."""


def _titles(schema: dict[str, object], fields: dict[str, object]) -> dict[str, str]:
    """Return the titles that a form gives to the fields shown, and no others."""
    properties = schema.get("properties", {})
    assert isinstance(properties, dict)  # Deployment checked the schema.
    return {
        name: str(prop["title"])
        for name, prop in properties.items()
        if name in fields and isinstance(prop, dict) and "title" in prop
    }


def previous_answers(
    db: Session, reader: Engine | None, user_id: UUID, task_id: UUID
) -> dict[str, object] | None:
    """Return what the actor last submitted for a step that a revert opened again.

    Without a reader the form starts empty: the person can still do the task.
    """
    task = db.get_one(Task, task_id)
    if task.actor_id != user_id or task.status != "waiting":
        return None
    opened = db.get_one(Activation, task.activation_id)
    last = db.exec(
        select(Task)
        .join(Activation, col(Activation.id) == col(Task.activation_id))
        .where(
            Activation.run_id == opened.run_id,
            Activation.step_id == opened.step_id,
            col(Activation.reverted_seq).is_not(None),
            Task.actor_id == user_id,
            Task.status == "submitted",
        )
        .order_by(col(Activation.reverted_seq).desc())
        .limit(1)
    ).first()
    if last is None or last.data_ref is None:
        return None
    if reader is None:
        logger.warning("Earlier answers are not shown: no reader is configured.")
        return None
    try:
        with Session(reader) as data:
            record = data.get(DataRecord, last.data_ref)
            return record.body if record else None
    except SQLAlchemyError:
        logger.warning("Earlier answers are not shown: the reader is unavailable.")
        return None


def deliverables(
    db: Session, reader: Engine | None, user_id: UUID, run_id: UUID
) -> schemas.Deliverables:
    """Return authorised fields by step and the revision they were read at."""
    run = db.exec(
        select(Run).where(Run.id == run_id).with_for_update(read=True)
    ).one_or_none()
    if run is None:
        raise LookupError
    rows = db.exec(
        select(Task, Activation.step_id)
        .join(Activation)
        # What a revert set aside no longer counts (ADR-0124).
        .where(Activation.run_id == run_id, col(Activation.reverted_seq).is_(None))
    ).all()
    waiting = {
        step
        for task, step in rows
        if task.actor_id == user_id and task.status == "waiting"
    }
    own = {task.id for task, _ in rows if task.submitted_by_id == user_id}
    xml = db.get_one(DefinitionAsset, (run.definition_id, "process.bpmn")).content
    grants: dict[str, set[str]] = defaultdict(set)
    names: dict[str, str | None] = {}
    document = parse_bpmn(xml)
    process = document.process
    (start,) = process.findall(f"{{{BPMN}}}startEvent")
    names[start.attrib["id"]] = start.get("name")
    for node in process.findall(f"{{{BPMN}}}userTask"):
        step = node.attrib["id"]
        names[step] = node.get("name")
        extensions = f"{{{BPMN}}}extensionElements/{{{PW}}}"
        if step in waiting:
            for source in node.findall(extensions + "input"):
                grants[source.attrib["step"]].add(source.attrib["field"])
        if run.completed_at is not None:
            for output in node.findall(extensions + "deliverable"):
                recipient = output.attrib["recipient"]
                allowed = (
                    user_id == run.starter_id
                    if recipient == "starter"
                    else user_id in active_members(db, run.definition_id, recipient)
                )
                if allowed:
                    grants[step].add(output.attrib["field"])
    if not (waiting or own or grants) and not visible(db, user_id, run_id):
        raise LookupError
    records = {
        (task.data_ref, task.submitted_seq): (step, task.id in own)
        for task, step in rows
        if task.data_ref is not None and (task.id in own or step in grants)
    }
    starter = user_id == run.starter_id
    if run.kickoff_ref is not None and (starter or start.attrib["id"] in grants):
        # `start` always records kickoff values with the first event (ADR-0111).
        # The starter wrote them, so they read all of them, as with own submissions.
        records[run.kickoff_ref, 1] = (start.attrib["id"], starter)
    if not records:
        return schemas.Deliverables(
            steps={}, names={}, labels={}, links={}, head_seq=run.head_seq
        )
    if reader is None:
        raise ReaderUnavailable
    result: dict[str, dict[str, object] | None] = dict.fromkeys(
        step for step, _ in records.values()
    )
    query = select(DataRecord).where(
        DataRecord.run_id == run.id,
        tuple_(col(DataRecord.id), col(DataRecord.created_seq)).in_(list(records)),
    )
    try:
        with Session(reader) as data:
            for record in data.exec(query):
                step, submitted = records[record.id, record.created_seq]
                result[step] = {
                    key: value
                    for key, value in record.body.items()
                    if submitted or key in grants[step]
                }
    except SQLAlchemyError:
        raise ReaderUnavailable from None
    forms = task_forms(document)
    kickoff = start_form(document)
    if kickoff is not None:
        forms[start.attrib["id"]] = kickoff[1]
    return schemas.Deliverables(
        steps=result,
        names={step: names[step] for step in result},
        labels={
            step: _titles(forms[step], fields or {}) for step, fields in result.items()
        },
        links={
            step: link_fields(forms[step], fields or {})
            for step, fields in result.items()
        },
        head_seq=run.head_seq,
    )
