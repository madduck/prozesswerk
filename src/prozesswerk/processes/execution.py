"""Transactional execution of deployed, participant-assigned checklists."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4
from xml.etree.ElementTree import Element

from sqlalchemy import ColumnElement, and_, exists, func, insert, or_
from sqlmodel import Session, col, select

from ..auth.administration import require_admin
from ..auth.groups import effective_groups
from ..auth.sessions import RequestConflict
from ..auth.tokens import Access
from ..db.definitions import (
    ArchivedProcess,
    Definition,
    DefinitionAsset,
    DefinitionMember,
    DefinitionParticipant,
    DefinitionStartRule,
)
from ..db.identity import GroupMembership, User
from ..db.runs import Activation, DataRecord, Event, Run, RunAppointee, Task
from ..schemas import RunNotice
from . import notices, reverts
from .bpmn import BPMN, PW, Document, allows, completion_rule, parse_bpmn, required
from .deadlines import (
    due_at,
    handed_over_at,
    next_strategy,
    opens_late,
    past_due,
    standing,
    strategies,
    wait_again,
)
from .director import replay
from .forms import (
    chosen_people,
    date_defaults,
    fill_defaults,
    form_errors,
    people_errors,
    pool_names,
    start_form,
    task_forms,
    with_defaults,
)
from .routes import sends_back, settle
from .webhooks import record_outbox


class InvalidSubmission(ValueError):
    """Field errors safe for the API to return to the actor."""

    def __init__(self, fields: dict[str, str]) -> None:
        self.fields = fields


def active_members(db: Session, definition_id: UUID, participant: str) -> list[UUID]:
    binding = db.get_one(DefinitionParticipant, (definition_id, participant))
    users = select(User.id).where(col(User.is_active).is_(True))
    if binding.kind == "person":
        users = users.where(User.id == binding.ref)
    elif binding.kind == "group":
        users = (
            users.join(GroupMembership)
            .where(GroupMembership.group_id == binding.ref)
            .distinct()
        )
    else:
        listed = select(DefinitionMember.user_id).where(
            DefinitionMember.definition_id == definition_id,
            DefinitionMember.name == participant,
        )
        users = users.where(col(User.id).in_(listed))
    return list(db.exec(users.order_by(col(User.id))))


def _chosen(db: Session, run: Run, step: str, field: str) -> list[UUID]:
    """Return the people an earlier form's field named, from the event that recorded it.

    Identities come from the event, because the engine cannot read form values
    (ADR-0024). `_refusals` has already checked that each one is active. Only
    `RunStarted` has no step: it records the start form (ADR-0110).
    """
    recorded = db.exec(
        select(Event)
        .where(
            Event.run_id == run.id,
            col(Event.type).in_(("RunStarted", "TaskSubmitted")),
        )
        .order_by(col(Event.seq))
    ).all()
    # A step can be done again after a revert. Only the activation that counts
    # names its people.
    counts = {
        str(a.id)
        for a in db.exec(
            select(Activation).where(
                Activation.run_id == run.id, col(Activation.reverted_seq).is_(None)
            )
        )
    }
    event = next(
        (
            event
            for event in recorded
            if event.payload.get("step") == step
            and event.payload["activation_id"] in counts
            # Whoever abstains names nobody.
            and event.payload["choice"] == "count"
        ),
        recorded[0],
    )
    named = event.payload["named"]
    assert isinstance(named, dict)
    return sorted({UUID(str(person)) for person in named[field]})


def _refusals(
    db: Session,
    definition_id: UUID,
    schema: dict[str, object] | None,
    data: dict[str, object],
) -> tuple[dict[str, object], dict[str, str]]:
    """Return the data to store, and field codes for values it refuses.

    Defaults are filled in before the rest is checked (ADR-0126).
    """
    filled, errors = fill_defaults(schema, data)
    if errors:
        return filled, errors
    errors = form_errors(schema, filled)
    if errors:
        return filled, errors
    pools = {
        name: {str(member) for member in active_members(db, definition_id, name)}
        for name in pool_names(schema)
    }
    return filled, people_errors(schema or {}, filled, pools)


def _naming(
    schema: dict[str, object] | None, data: dict[str, object]
) -> dict[str, object]:
    """Return the event fields that record the people a form names (ADR-0092)."""
    if not pool_names(schema):
        return {}
    return {"named": chosen_people(schema, data), "schema_version": 2}


def _appoint(
    db: Session,
    run: Run,
    schema: dict[str, object] | None,
    data: dict[str, object],
) -> None:
    """Add the people a form names to the run's appointees, once each."""
    known = set(
        db.exec(select(RunAppointee.user_id).where(RunAppointee.run_id == run.id))
    )
    named = {UUID(u) for names in chosen_people(schema, data).values() for u in names}
    for user in sorted(named - known):
        db.add(RunAppointee(run_id=run.id, user_id=user, first_seq=run.head_seq))


def startable(user_id: UUID) -> ColumnElement[bool]:
    """Match definitions whose start rule admits the user, as `active_members` does.

    `start` and the catalogue filter both use this clause, so they cannot drift.
    """
    member = exists().where(
        col(GroupMembership.group_id) == col(DefinitionParticipant.ref),
        col(GroupMembership.user_id) == user_id,
    )
    listed = exists().where(
        col(DefinitionMember.definition_id) == col(DefinitionParticipant.definition_id),
        col(DefinitionMember.name) == col(DefinitionParticipant.name),
        col(DefinitionMember.user_id) == user_id,
    )
    return exists().where(
        col(DefinitionStartRule.definition_id) == col(Definition.id),
        col(DefinitionParticipant.definition_id) == col(Definition.id),
        col(DefinitionParticipant.name) == col(DefinitionStartRule.ref),
        or_(
            and_(
                col(DefinitionParticipant.kind) == "person",
                col(DefinitionParticipant.ref) == user_id,
            ),
            and_(col(DefinitionParticipant.kind) == "group", member),
            and_(col(DefinitionParticipant.kind) == "people", listed),
        ),
        exists().where(col(User.id) == user_id, col(User.is_active).is_(True)),
    )


def _event(
    db: Session,
    run: Run,
    at: datetime,
    kind: str,
    access: Access | None = None,
    /,
    **payload: object,
) -> None:
    run.head_seq += 1
    # Insert now rather than at flush: an outbox row refers to this event, and the
    # unit of work could write that row first (ADR-0093). No autoflush either, as
    # callers record events while rows are half-updated.
    with db.no_autoflush:
        db.execute(
            insert(Event).values(
                run_id=run.id,
                seq=run.head_seq,
                definition_id=run.definition_id,
                type=kind,
                recorded_at=at,
                actor_id=access.user_id if access else None,
                session_id=access.session_id if access else None,
                payload={"schema_version": 1, **payload},
            )
        )
    record_outbox(db, run, kind, payload.get("step"), at)
    notices.notify(db, RunNotice(run_id=run.id, head_seq=run.head_seq))


def _complete(
    db: Session,
    run: Run,
    at: datetime,
    step: Activation,
    output: UUID | None,
    successors: list[str],
) -> None:
    _event(
        db,
        run,
        at,
        "StepCompleted",
        step=step.step_id,
        activation_id=str(step.id),
        output={
            "outcome": step.outcome,
            "data_ref": str(output) if output else None,
        },
        successors=successors,
    )


def _active_starter(db: Session, run: Run) -> list[UUID]:
    active = select(User.id).where(
        User.id == run.starter_id, col(User.is_active).is_(True)
    )
    return list(db.exec(active))


def _people(db: Session, run: Run, participant: str | None) -> list[UUID]:
    """Return the active people of a participant, or the starter if there is none."""
    if participant is None:
        return _active_starter(db, run)
    return active_members(db, run.definition_id, participant)


def _closers(db: Session, run: Run, document: Document, step: str) -> list[UUID] | None:
    """Return who may close this vote, or None if it closes by itself (ADR-0129).

    Raises:
        ValueError: Nobody who may close it has an active account.
    """
    if not allows(document, step, "close"):
        return None
    close = document.process.find(
        f"{{{BPMN}}}userTask[@id='{step}']/{{{BPMN}}}extensionElements/{{{PW}}}close"
    )
    assert close is not None
    people = _people(db, run, close.get("ref"))
    if not people:
        raise ValueError("actor_resolution_failed")
    return people


@dataclass(frozen=True)
class _Opening:
    """Who gets a step that opens, when it is due, and what happens then."""

    source: str
    participant: str | None
    deadline: datetime | None
    escalation: int | None


def _opening(
    document: Document,
    node: Element,
    earlier: Iterable[Activation],
    at: datetime,
    participant: str | None,
) -> _Opening:
    """Return how a step opens: anew, or as it stood when it was set aside.

    A step that opens again keeps its people and its due date. A strategy that has
    applied does not apply again (ADR-0125, ADR-0131).
    """
    step = node.attrib["id"]
    last, position = standing(document, step, earlier)
    if last is not None:
        source, chosen = last.actor_source, last.participant
        deadline = last.deadline_at
    else:
        actor = node.find(f"{{{BPMN}}}extensionElements/{{{PW}}}actor")
        assert actor is not None
        source = actor.attrib["source"]
        chosen = participant or actor.get("ref") if source == "participant" else None
        deadline = due_at(document, step, at)
    return _Opening(
        source, chosen, deadline, next_strategy(document, step, position, deadline, at)
    )


def _advance(
    db: Session,
    run: Run,
    at: datetime,
    xml: bytes,
    finished: Activation | None = None,
    output: UUID | None = None,
    participant: str | None = None,
    handover: _Opening | None = None,
) -> None:
    """Open the steps that became ready, overriding their participant if `participant` is set.

    Only `start` sets `participant`, for the single step its start event leads to.
    Only `escalate` sets `handover`, for the single step that it set aside.
    """
    completed = db.exec(
        select(Event)
        .where(Event.run_id == run.id, Event.type == "StepCompleted")
        .order_by(col(Event.seq))
    )
    earlier = db.exec(
        select(Activation)
        .where(Activation.run_id == run.id)
        .order_by(col(Activation.activated_at), col(Activation.caused_by_seq))
    ).all()
    aside = {str(a.id) for a in earlier if a.reverted_seq is not None}
    outcomes = {str(a.id): str(a.outcome) for a in earlier}
    history = [
        (str(event.payload["step"]), outcomes[str(event.payload["activation_id"])])
        for event in completed
        if event.payload["activation_id"] not in aside
    ]
    if finished is not None:
        history.append((finished.step_id, str(finished.outcome)))
    progress = replay(xml, history)
    opened = {
        a.step_id for a in earlier if a.status == "open" and a.reverted_seq is None
    }
    pending = {step: uuid4() for step in progress.ready if step not in opened}
    parent = None
    if finished is not None:
        parent = finished.id
        _complete(db, run, at, finished, output, list(map(str, pending.values())))
    if progress.finished:
        run.status = "completed"
        run.completed_at = at
        _event(db, run, at, "RunCompleted", ends=list(progress.ends))
        return
    cause = run.head_seq
    assignments: list[tuple[Activation, UUID]] = []
    document = parse_bpmn(xml)
    forms = (
        task_forms(document) if f"{{{PW}}}timeZone" in document.process.attrib else {}
    )
    for node in document.process.findall(f"{{{BPMN}}}userTask"):
        step = node.attrib["id"]
        if step not in pending:
            continue
        opening = handover or _opening(document, node, earlier, at, participant)
        origin: dict[str, object] = {}
        if opening.source == "field":
            actor = node.find(f"{{{BPMN}}}extensionElements/{{{PW}}}actor")
            assert actor is not None
            origin = {
                "source": {"step": actor.attrib["step"], "field": actor.attrib["field"]}
            }
            members = _chosen(db, run, actor.attrib["step"], actor.attrib["field"])
        else:
            if opening.participant is not None:
                # The start form can choose it, and replay cannot read form values.
                origin = {"participant": opening.participant}
            members = _people(db, run, opening.participant)
        if not members:
            raise ValueError("actor_resolution_failed")
        _, expr = completion_rule(document, step)
        result = required(expr, len(members))
        assert result is not None  # Deployment checked the rule.
        if result > len(members):
            raise RequestConflict("too_few_actors")
        closers = _closers(db, run, document, step)
        if closers is not None:
            origin["closers"] = list(map(str, closers))
        deadline = opening.deadline
        if deadline is not None:
            origin["deadline_at"] = deadline.isoformat()
        if opening.escalation is not None:
            origin["escalation"] = opening.escalation
        activation = Activation(
            id=pending[step],
            run_id=run.id,
            step_id=step,
            status="open",
            actor_source=opening.source,
            participant=opening.participant,
            completion_expr=expr,
            completion_result=result,
            activated_at=at,
            date_defaults=date_defaults(document, forms.get(step), at, deadline),
            deadline_at=deadline,
            escalation=opening.escalation,
            opened_late=opens_late(opening.escalation, deadline, at),
            closers=closers,
            caused_by_seq=cause,
            parent_activation_id=parent,
        )
        db.add(activation)
        _event(
            db,
            run,
            at,
            "StepActivated",
            step=step,
            activation_id=str(activation.id),
            actors=list(map(str, members)),
            completion_expr=expr,
            completion_result=result,
            parent_activation_id=str(parent) if parent else None,
            actor_source=opening.source,
            schema_version=2,
            **origin,
        )
        assignments.extend((activation, member) for member in members)
    db.flush()
    for activation, member in assignments:
        task = Task(
            activation_id=activation.id,
            actor_id=member,
            status="waiting",
            created_seq=run.head_seq + 1,
        )
        db.add(task)
        _event(
            db,
            run,
            at,
            "TaskCreated",
            step=activation.step_id,
            activation_id=str(activation.id),
            actor=str(member),
            task_id=str(task.id),
        )


def start(
    db: Session,
    definition_id: UUID,
    access: Access,
    at: datetime,
    kickoff: dict[str, object] | None = None,
    name: str | None = None,
) -> Run:
    """Check the start rule, validate kickoff data and open the first assignments.

    Raises:
        InvalidSubmission: The kickoff data does not match the start form.
        ValueError: The chosen first actor has no active members.
        RequestConflict: The process is archived, or this version is not its latest.
    """
    kickoff = kickoff or {}
    definition = db.get(Definition, definition_id)
    if definition is None:
        raise LookupError
    admitted = select(Definition.id).where(
        Definition.id == definition_id, startable(access.user_id)
    )
    if db.exec(admitted).first() is None:
        raise PermissionError
    if db.get(ArchivedProcess, definition.name) is not None:
        raise RequestConflict("process_archived")
    latest = db.exec(
        select(func.max(Definition.version)).where(Definition.name == definition.name)
    ).one()
    if definition.version != latest:
        raise RequestConflict("superseded_definition")
    xml = db.get_one(DefinitionAsset, (definition_id, "process.bpmn")).content
    document = parse_bpmn(xml)
    form = start_form(document)
    schema = form[1] if form else None
    schema = with_defaults(schema, date_defaults(document, schema, at))
    kickoff, errors = _refusals(db, definition_id, schema, kickoff)
    if errors:
        raise InvalidSubmission(errors)
    run = Run(
        definition_id=definition_id,
        starter_id=access.user_id,
        name=name,
        status="running",
        head_seq=0,
        started_at=at,
    )
    db.add(run)
    db.flush()
    payload = _naming(schema, kickoff)
    if name is not None:
        payload["name"] = name
    if kickoff:
        record = DataRecord(
            run_id=run.id,
            kind="kickoff",
            body=kickoff,
            schema_version=1,
            created_seq=1,
            created_at=at,
        )
        db.add(record)
        db.flush()
        run.kickoff_ref = record.id
        payload["kickoff_ref"] = str(record.id)
    _event(db, run, at, "RunStarted", access, version=definition.version, **payload)
    _appoint(db, run, schema, kickoff)
    first = kickoff.get("first_participant")
    _advance(
        db,
        run,
        at,
        xml,
        None,
        participant=first if isinstance(first, str) and first else None,
    )
    return run


def cancel(db: Session, run_id: UUID, access: Access, reason: str, at: datetime) -> Run:
    """Stop a running run, record who did so and why, and close its waiting tasks.

    Activations stay open in the log, as the run no longer advances them. Nothing
    is shown as waiting afterwards (ADR-0087).

    Raises:
        PermissionError: The caller is not an administrator.
        LookupError: The run does not exist.
        RequestConflict: The run is not running.
    """
    require_admin(db, access.user_id)
    run = db.get(Run, run_id, with_for_update=True, populate_existing=True)
    if run is None:
        raise LookupError
    if run.status != "running":
        raise RequestConflict("run_not_running")
    run.status = "cancelled"
    _event(db, run, at, "RunCancelled", access, reason=reason)
    for task in db.exec(
        select(Task)
        .join(Activation, col(Activation.id) == col(Task.activation_id))
        .where(Activation.run_id == run.id, col(Task.status) == "waiting")
    ):
        task.status = "cancelled"
        task.closed_seq = run.head_seq
    return run


def _reverting(
    db: Session, run_id: UUID, head_seq: int
) -> tuple[Run, bytes, list[Activation], list[Task]]:
    """Lock an existing run and read what a revert or its undoing works on.

    Raises:
        RequestConflict: The run was cancelled, or changed since the caller read it.
    """
    run = db.get_one(Run, run_id, with_for_update=True, populate_existing=True)
    if run.status not in ("running", "completed"):
        raise RequestConflict("run_not_running")
    if run.head_seq != head_seq:
        raise RequestConflict("stale_revision")
    xml = db.get_one(DefinitionAsset, (run.definition_id, "process.bpmn")).content
    return run, xml, *_state(db, run)


def _state(db: Session, run: Run) -> tuple[list[Activation], list[Task]]:
    """Read every activation of a run, and every task."""
    activations = db.exec(select(Activation).where(Activation.run_id == run.id)).all()
    tasks = db.exec(
        select(Task)
        .join(Activation, col(Activation.id) == col(Task.activation_id))
        .where(Activation.run_id == run.id)
    ).all()
    return list(activations), list(tasks)


def _resume(db: Session, run: Run, at: datetime, xml: bytes) -> None:
    """Open what is ready now that other activations count."""
    run.status = "running"
    run.completed_at = None
    db.flush()
    _advance(db, run, at, xml)


def revert(
    db: Session,
    run_id: UUID,
    access: Access,
    target: str,
    reason: str,
    head_seq: int,
    at: datetime,
) -> Run:
    """Send a run back to a finished step, and set aside what followed from it.

    The caller must have checked that the user can see the run.

    Raises:
        PermissionError: The caller may not send the run back to this step.
        RequestConflict: The run was cancelled or changed, the step is not done, or
            nobody could do it again.
    """
    run, xml, activations, tasks = _reverting(db, run_id, head_seq)
    document = parse_bpmn(xml)
    step = reverts.current(activations).get(target)
    if step is None or step.status != "closed":
        raise RequestConflict("step_not_done")
    allowed = reverts.targets(document, run, activations, tasks, access.user_id)
    if target not in allowed:
        raise PermissionError("revert_not_allowed")
    _event(
        db,
        run,
        at,
        "RunReverted",
        access,
        target=target,
        undone=allowed[target],
        reason=reason,
        was_completed=run.status == "completed",
    )
    reverts.set_aside(
        activations, tasks, reverts.undone_with(document, target), run.head_seq
    )
    try:
        _resume(db, run, at, xml)
    except ValueError as error:
        raise RequestConflict("step_has_no_actor") from error
    return run


def _send_back(
    db: Session, run: Run, at: datetime, xml: bytes, blocked: Activation, target: str
) -> None:
    """Send the run back because a step was not approved, as its definition says."""
    activations, tasks = _state(db, run)
    document = parse_bpmn(xml)
    _event(
        db,
        run,
        at,
        "RunReverted",
        target=target,
        undone=reverts.undoes(document, activations, target),
        reason=None,
        was_completed=False,
        blocked={
            "step": blocked.step_id,
            "activation_id": str(blocked.id),
            # Left out for a block, as before votes could fall short.
            **({} if blocked.outcome == "veto" else {"outcome": blocked.outcome}),
        },
    )
    steps = reverts.undone_with(document, target)
    reverts.set_aside(activations, tasks, steps, run.head_seq)
    _resume(db, run, at, xml)


def undo_revert(
    db: Session,
    run_id: UUID,
    access: Access,
    reason: str | None,
    head_seq: int,
    at: datetime,
) -> Run:
    """Undo the latest revert: what it set aside counts again.

    Whoever sent the run back may do so until someone works on a reopened step. An
    administrator may also do it later, with a reason, which sets that work aside.
    The caller must have checked that the user can see the run.

    Raises:
        PermissionError: The caller neither sent the run back nor administers.
        InvalidSubmission: Work would be set aside without a reason.
        RequestConflict: There is nothing to undo, or it is too late.
    """
    run, xml, activations, tasks = _reverting(db, run_id, head_seq)
    document = parse_bpmn(xml)
    recorded = db.exec(
        select(Event)
        .where(
            Event.run_id == run.id,
            col(Event.type).in_(("RunReverted", "RevertUndone")),
        )
        .order_by(col(Event.seq))
    )
    last = reverts.latest(recorded)
    if last is None:
        raise RequestConflict("no_revert")
    handovers = db.exec(
        select(Event.seq).where(Event.run_id == run.id, Event.type == "EscalationFired")
    ).all()
    discarded = reverts.discards(document, last, activations, tasks, handovers)
    if "Administrators" not in effective_groups(db, access.user_id):
        if last.actor_id != access.user_id:
            raise PermissionError("undo_not_allowed")
        if discarded:
            raise RequestConflict("work_since_revert")
    if discarded and reason is None:
        raise InvalidSubmission({"reason": "required"})
    people = {t.actor_id for t in reverts.returning(activations, tasks, last.seq)}
    gone = select(User.id).where(
        col(User.id).in_(people), col(User.is_active).is_(False)
    )
    if db.exec(gone).first() is not None:
        raise RequestConflict("actor_inactive")
    _event(
        db,
        run,
        at,
        "RevertUndone",
        access,
        reverted_seq=last.seq,
        discarded=discarded,
        reason=reason,
    )
    steps = reverts.undone_with(document, str(last.payload["target"]))
    reverts.set_aside(activations, tasks, steps, run.head_seq)
    # At most one open activation counts per step, so make room before restoring.
    db.flush()
    wait_again(document, reverts.restore(activations, tasks, last.seq), at)
    _resume(db, run, at, xml)
    return run


def archive(db: Session, run_id: UUID, access: Access, at: datetime) -> Run:
    """Hide a run that has ended from the default list, keeping its events (ADR-0087).

    Raises:
        PermissionError: The caller is not an administrator.
        LookupError: The run does not exist.
        RequestConflict: The run is archived already, or it is still running.
    """
    require_admin(db, access.user_id)
    run = db.get(Run, run_id, with_for_update=True, populate_existing=True)
    if run is None:
        raise LookupError
    if run.status == "archived":
        raise RequestConflict("run_already_archived")
    if run.status == "running":
        raise RequestConflict("run_not_cancelled")
    run.status = "archived"
    _event(db, run, at, "RunArchived", access)
    return run


def rename(db: Session, run_id: UUID, access: Access, name: str, at: datetime) -> Run:
    """Give a run a new name, as its starter only, and record the change (ADR-0102).

    Raises:
        PermissionError: The caller did not start the run.
        LookupError: The run does not exist.
    """
    run = db.get(Run, run_id, with_for_update=True, populate_existing=True)
    if run is None:
        raise LookupError
    if run.starter_id != access.user_id:
        raise PermissionError
    run.name = name
    _event(db, run, at, "RunRenamed", access, name=name)
    return run


def proxy_steps(document: Document) -> set[str]:
    """Return the user tasks whose designer allows a proxy submission (ADR-0083)."""
    return {
        task.attrib["id"]
        for task in document.process.findall(f"{{{BPMN}}}userTask")
        if task.find(f"{{{BPMN}}}extensionElements/{{{PW}}}proxy") is not None
    }


def submit(
    db: Session,
    task_id: UUID,
    access: Access,
    head_seq: int,
    data: dict[str, object],
    at: datetime,
    *,
    reason: str | None = None,
    choice: str = "count",
) -> Run:
    """Serialise competing submissions on the run before reading task state.

    A block (``veto``) needs a ``reason``, an abstention (``note``) may have one, and
    neither carries form values. With a reason for ordinary work, or for someone
    else's task, an administrator records the submission for the assigned person,
    where the step declares ``pw:proxy`` (ADR-0083).
    """
    declining = choice != "count"
    proxy = reason is not None and not declining
    if proxy:
        require_admin(db, access.user_id)
    run = db.exec(
        select(Run)
        .join(Activation)
        .join(Task)
        .where(Task.id == task_id)
        .with_for_update(of=Run)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if run is None:
        raise LookupError
    if run.status != "running":
        raise RequestConflict("run_not_running")
    task = db.get_one(Task, task_id, populate_existing=True)
    if declining and task.actor_id != access.user_id:
        proxy = "Administrators" in effective_groups(db, access.user_id)
    if not proxy:
        if task.actor_id != access.user_id:
            raise LookupError
    elif task.actor_id == access.user_id:
        raise RequestConflict("use_own_submission")
    if task.status == "submitted":
        raise RequestConflict("already_submitted")
    if task.status != "waiting":
        raise RequestConflict("activation_closed")
    if run.head_seq != head_seq:
        raise RequestConflict("stale_revision")
    activation = db.get_one(Activation, task.activation_id, populate_existing=True)
    if past_due(activation, at):
        raise RequestConflict("deadline_passed")
    xml = db.get_one(DefinitionAsset, (run.definition_id, "process.bpmn")).content
    document = parse_bpmn(xml)
    if proxy and activation.step_id not in proxy_steps(document):
        raise PermissionError("proxy_not_allowed")
    if declining and not allows(document, activation.step_id, choice):
        raise PermissionError(f"{choice}_not_allowed")
    if reason is None and (choice == "veto" or proxy):
        raise InvalidSubmission({"reason": "required"})
    # Someone who does not approve answers no form.
    schema = (
        None
        if declining
        else with_defaults(
            task_forms(document).get(activation.step_id), activation.date_defaults
        )
    )
    data, errors = _refusals(db, run.definition_id, schema, data)
    if errors:
        raise InvalidSubmission(errors)
    if data:
        record = DataRecord(
            run_id=run.id,
            kind="form_submission",
            body=data,
            schema_version=1,
            created_seq=run.head_seq + 1,
            created_at=at,
        )
        db.add(record)
        db.flush()
        task.data_ref = record.id
    common = {"step": activation.step_id, "activation_id": str(activation.id)}
    source = "proxy" if proxy else "self"
    detail = {} if reason is None else {"reason": reason}
    if proxy:
        detail["on_behalf_of"] = str(task.actor_id)
    _event(
        db,
        run,
        at,
        "TaskSubmitted",
        access,
        **common,
        task_id=str(task.id),
        choice=choice,
        data_ref=str(task.data_ref) if task.data_ref else None,
        submitted_by=str(access.user_id),
        source=source,
        **detail,
        **_naming(schema, data),
    )
    task.status = "submitted"
    task.submitted_by_id = access.user_id
    task.submitted_seq = run.head_seq
    task.choice = choice
    task.source = source
    task.reason = reason
    _appoint(db, run, schema, data)
    tasks = list(db.exec(select(Task).where(Task.activation_id == activation.id)))
    rule, _ = completion_rule(document, activation.step_id)
    result = settle(
        rule,
        activation.completion_result,
        tasks,
        closing=None if activation.closers is None else False,
    )
    if result is not None:
        _close(db, run, at, xml, activation, tasks, result, output=task.data_ref)
    return run


def _close(
    db: Session,
    run: Run,
    at: datetime,
    xml: bytes,
    activation: Activation,
    tasks: list[Task],
    result: tuple[str, str],
    *,
    output: UUID | None = None,
    access: Access | None = None,
) -> None:
    """End a step as `result` says, and continue on the path for that."""
    activation.status = "closed"
    activation.closed_at = at
    activation.close_reason, activation.outcome = reason, outcome = result
    activation.count_total = sum(task.choice == "count" for task in tasks)
    _event(
        db,
        run,
        at,
        "ActivationClosed",
        access,
        step=activation.step_id,
        activation_id=str(activation.id),
        reason=reason,
        outcome=outcome,
    )
    for task in tasks:
        if task.status == "waiting":
            task.status = "cancelled"
        task.closed_seq = run.head_seq
    target = sends_back(parse_bpmn(xml), activation.step_id, outcome)
    if target is None:
        _advance(db, run, at, xml, activation, output)
    else:
        _complete(db, run, at, activation, output, [])
        _send_back(db, run, at, xml, activation, target)


def _locked(
    db: Session, activation_id: UUID, *, wait: bool = True
) -> tuple[Run | None, Activation]:
    """Lock the run of an activation, and read both as they are now.

    Without `wait`, there is no run if someone else is changing it.
    """
    run = db.exec(
        select(Run)
        .join(Activation)
        .where(Activation.id == activation_id)
        .with_for_update(of=Run, skip_locked=not wait)
        .execution_options(populate_existing=True)
    ).one_or_none()
    return run, db.get_one(Activation, activation_id, populate_existing=True)


def close(
    db: Session, activation_id: UUID, access: Access, head_seq: int, at: datetime
) -> Run:
    """Close a vote by hand, with the answers there are (ADR-0040, ADR-0129).

    The caller must have checked that the user can see the run.

    Raises:
        PermissionError: The caller is not one of the people who may close it.
        RequestConflict: The vote or its run has ended, changed since the caller read
            it, or its due date is about to close it.
    """
    run, activation = _locked(db, activation_id)
    assert run is not None
    if access.user_id not in (activation.closers or ()):
        raise PermissionError("close_not_allowed")
    if run.status != "running":
        raise RequestConflict("run_not_running")
    if activation.status != "open" or activation.reverted_seq is not None:
        raise RequestConflict("activation_closed")
    if run.head_seq != head_seq:
        raise RequestConflict("stale_revision")
    if past_due(activation, at):
        raise RequestConflict("deadline_passed")
    xml = db.get_one(DefinitionAsset, (run.definition_id, "process.bpmn")).content
    tasks = list(db.exec(select(Task).where(Task.activation_id == activation.id)))
    rule, _ = completion_rule(parse_bpmn(xml), activation.step_id)
    result = settle(rule, activation.completion_result, tasks, closing=True)
    assert result is not None
    _close(db, run, at, xml, activation, tasks, result, access=access)
    return run


def escalate(db: Session, activation_id: UUID, at: datetime) -> bool:
    """Apply the next strategy to a step whose due date has passed (ADR-0131).

    A strategy that hands the step to nobody, or to fewer people than it needs, is
    skipped. If none is left, the step stays open. So does a step that opened late,
    because nobody had time for it. Return False if there is nothing to do now,
    because the step ended or changed, or someone else is changing the run.
    """
    run, activation = _locked(db, activation_id, wait=False)
    if (
        run is None
        or run.status != "running"
        or activation.status != "open"
        or activation.reverted_seq is not None
        or not past_due(activation, at)
    ):
        return False
    assert activation.escalation is not None  # Otherwise it only informs.
    xml = db.get_one(DefinitionAsset, (run.definition_id, "process.bpmn")).content
    document = parse_bpmn(xml)
    tasks = list(db.exec(select(Task).where(Task.activation_id == activation.id)))
    plan = strategies(document, activation.step_id)
    about = {"step": activation.step_id, "activation_id": str(activation.id)}
    for position in range(activation.escalation, len(plan)):
        strategy = plan[position]
        if strategy is None:
            if activation.opened_late:
                break
            _event(
                db, run, at, "EscalationFired", **about, action="end", position=position
            )
            result = settle("", activation.completion_result, tasks, late=True)
            assert result is not None
            _close(db, run, at, xml, activation, tasks, result)
            return True
        people = _people(db, run, strategy.participant)
        needed = required(activation.completion_expr, len(people))
        if not people or needed is None or needed > len(people):
            continue
        _event(
            db, run, at, "EscalationFired", **about, action="assign", position=position
        )
        reverts.set_aside([activation], tasks, {activation.step_id}, run.head_seq)
        # At most one open activation counts per step, so make room for the next.
        db.flush()
        handover = _Opening(
            strategy.source,
            strategy.participant,
            handed_over_at(document, strategy, at),
            position + 1 if position + 1 < len(plan) else None,
        )
        _advance(db, run, at, xml, handover=handover)
        return True
    _event(db, run, at, "EscalationFired", **about, action="none", position=None)
    activation.escalation = None
    return True
