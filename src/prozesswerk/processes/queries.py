"""Read checklist projections and event metadata without loading form values."""

from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any, Literal, NamedTuple
from uuid import UUID

from pydantic import AwareDatetime, TypeAdapter
from sqlalchemy import ColumnElement, and_, exists, func, or_, tuple_
from sqlmodel import Session, col, select
from sqlmodel.sql.expression import SelectOfScalar

from .. import schemas
from ..auth.groups import effective_groups
from ..db.definitions import (
    Definition,
    DefinitionAsset,
    DefinitionMember,
    DefinitionParticipant,
)
from ..db.identity import Group, GroupMembership, User
from ..db.runs import Activation, Event, Run, RunAppointee, Task, closes
from . import cursors, reverts
from .bpmn import BPMN, PW, Document, allows, completion_rule, parse_bpmn
from .deadlines import Handover, strategies
from .execution import active_members
from .forms import PERSON, POOL, task_forms, time_zone, with_defaults
from .graph import steps_in_order
from .routes import led_to, routes
from .verification import compare

_RUN_KEY = TypeAdapter(tuple[AwareDatetime, UUID])


def verify_run(db: Session, user_id: UUID, run_id: UUID) -> schemas.ReplayReport:
    """Hold a shared run lock so all reads see the same command boundary."""
    if not _oversight(db, user_id):
        raise LookupError
    run = db.exec(
        select(Run).where(Run.id == run_id).with_for_update(read=True)
    ).one_or_none()
    if run is None:
        raise LookupError
    history = db.exec(
        select(Event).where(Event.run_id == run_id).order_by(col(Event.seq))
    ).all()
    xml = db.get_one(DefinitionAsset, (run.definition_id, "process.bpmn")).content
    version = db.get_one(Definition, run.definition_id).version
    activations = db.exec(select(Activation).where(Activation.run_id == run_id)).all()
    tasks = db.exec(
        select(Task).join(Activation).where(Activation.run_id == run_id)
    ).all()
    named = db.exec(select(RunAppointee).where(RunAppointee.run_id == run_id)).all()
    return schemas.ReplayReport(
        run_id=run_id,
        head_seq=len(history),
        mismatches=compare(xml, version, history, run, activations, tasks, named),
    )


def _oversight(db: Session, user_id: UUID) -> bool:
    return bool(effective_groups(db, user_id) & {"Administrators", "Auditors"})


def _participant(user_id: UUID) -> ColumnElement[bool]:
    assigned = select(Activation.run_id).join(Task).where(Task.actor_id == user_id)
    named = select(RunAppointee.run_id).where(RunAppointee.user_id == user_id)
    closing = select(Activation.run_id).where(closes(user_id))
    return (
        (col(Run.starter_id) == user_id)
        | col(Run.id).in_(assigned)
        | col(Run.id).in_(named)
        | col(Run.id).in_(closing)
        | col(Run.id).in_(_declared_ahead(user_id))
    )


def _declared_ahead(user_id: UUID) -> SelectOfScalar[UUID]:
    """Running runs with a step still ahead that the user is declared for (ADR-0106).

    shortcut: a participant reused by a later step stops counting once its first
    step opens, because the step's binding is not stored per step; upgrade with a
    per-step table when a process needs that.
    """
    member_of = select(GroupMembership.group_id).where(
        GroupMembership.user_id == user_id
    )
    listed = exists().where(
        col(DefinitionMember.definition_id) == col(DefinitionParticipant.definition_id),
        col(DefinitionMember.name) == col(DefinitionParticipant.name),
        col(DefinitionMember.user_id) == user_id,
    )
    active = exists().where(col(User.id) == user_id, col(User.is_active).is_(True))
    opened = exists().where(
        col(Activation.run_id) == col(Run.id),
        col(Activation.participant) == col(DefinitionParticipant.name),
        # A handover also sets an opening aside, but the step does not come back.
        or_(
            col(Activation.reverted_seq).is_(None),
            exists().where(
                col(Event.run_id) == col(Run.id),
                col(Event.seq) == col(Activation.reverted_seq),
                col(Event.type) == "EscalationFired",
            ),
        ),
    )
    return (
        select(Run.id)
        .join(
            DefinitionParticipant,
            col(DefinitionParticipant.definition_id) == col(Run.definition_id),
        )
        .where(
            col(Run.status) == "running",
            active,
            # Whoever only gets a step if it is handed to them sees the run then.
            col(DefinitionParticipant.on_escalation).is_(False),
            or_(
                (col(DefinitionParticipant.kind) == "person")
                & (col(DefinitionParticipant.ref) == user_id),
                (col(DefinitionParticipant.kind) == "group")
                & col(DefinitionParticipant.ref).in_(member_of),
                and_(col(DefinitionParticipant.kind) == "people", listed),
            ),
            ~opened,
        )
        .correlate(None)
    )


def participates(db: Session, user_id: UUID, run_id: UUID) -> bool:
    """Tell whether the user may see the run through the process (ADR-0106)."""
    query = select(Run.id).where(Run.id == run_id, _participant(user_id))
    return db.exec(query).first() is not None


def visible(db: Session, user_id: UUID, run_id: UUID) -> bool:
    """Tell whether the user may see the run, by the rule of GET /runs/{id}."""
    return _oversight(db, user_id) or participates(db, user_id, run_id)


def notified(db: Session, user_id: UUID, run_id: UUID) -> bool:
    """Tell whether a change notice for the run may reach the user (ADR-0091)."""
    return visible(db, user_id, run_id)


def _run_views(db: Session, rows: Sequence[Run]) -> list[schemas.RunView]:
    _, labels = _definitions(db, {row.definition_id for row in rows})
    definitions = {row.id: row.definition_id for row in rows}
    running = {row.id for row in rows if row.status == "running"}
    steps: dict[UUID, dict[str, schemas.ActiveStep]] = defaultdict(dict)
    waiting = and_(
        col(Task.activation_id) == Activation.id, col(Task.status) == "waiting"
    )
    for activation, user in db.exec(
        select(Activation, User)
        .outerjoin(Task, waiting)
        .outerjoin(User, col(User.id) == Task.actor_id)
        .where(
            col(Activation.run_id).in_(running),
            Activation.status == "open",
            col(Activation.reverted_seq).is_(None),
        )
        .order_by(Activation.step_id, User.display_name, col(User.id))
    ):
        step = steps[activation.run_id].setdefault(
            activation.step_id,
            schemas.ActiveStep(
                id=activation.step_id,
                name=labels[definitions[activation.run_id], activation.step_id].name,
                deadline_at=activation.deadline_at,
                waiting_on=[],
            ),
        )
        if user is not None:
            step.waiting_on.append(
                schemas.Person(id=user.id, display_name=user.display_name)
            )
    # An archived run keeps its completion time.
    completed = {row.id for row in rows if row.completed_at is not None}
    ends: dict[UUID, list[str]] = {}
    for event in db.exec(
        select(Event)
        .where(col(Event.run_id).in_(completed), Event.type == "RunCompleted")
        .order_by(col(Event.seq))
    ):
        # A run that was sent back completes again. Older events name no end point.
        reached = event.payload.get("ends", [])
        assert isinstance(reached, list)
        names = [labels[definitions[event.run_id], end].name for end in reached]
        ends[event.run_id] = [name for name in names if name]
    return [
        schemas.RunView(
            **row.model_dump(),
            active_steps=list(steps[row.id].values()),
            results=ends.get(row.id, []),
        )
        for row in rows
    ]


def runs(
    db: Session,
    user_id: UUID,
    limit: int,
    cursor: str | None,
    team: str | None = None,
    archived: bool = False,
    status: Collection[schemas.RunStatus] = (),
) -> schemas.RunPage:
    """List visible runs by most recent event, newest first.

    With ``team``, keep only runs with an open step bound to that group. The
    caller's visibility still applies, so the team queue adds no access. Archived
    runs are left out unless ``archived`` asks for only them (ADR-0087). With
    ``status``, keep only runs in one of these states.

    Raises:
        ValueError: The cursor is not one that a previous page returned.
    """
    activity = func.coalesce(
        select(Event.recorded_at)
        .where(Event.run_id == Run.id, Event.seq == Run.head_seq)
        .scalar_subquery(),
        Run.started_at,
    )
    query = select(Run, activity)
    if not _oversight(db, user_id):
        query = query.where(_participant(user_id))
    query = query.where(
        col(Run.status) == "archived" if archived else col(Run.status) != "archived"
    )
    if status:
        query = query.where(col(Run.status).in_(status))
    if team is not None:
        waiting_for_team = (
            select(Activation.run_id)
            .join(Run, col(Run.id) == Activation.run_id)
            .join(
                DefinitionParticipant,
                and_(
                    col(DefinitionParticipant.definition_id) == col(Run.definition_id),
                    col(DefinitionParticipant.name) == col(Activation.participant),
                ),
            )
            .join(Group, col(Group.id) == col(DefinitionParticipant.ref))
            .where(
                col(Activation.status) == "open",
                col(Activation.reverted_seq).is_(None),
                col(Run.status) == "running",
                col(DefinitionParticipant.kind) == "group",
                col(Group.name) == team,
            )
            .correlate(None)
        )
        query = query.where(col(Run.id).in_(waiting_for_team))
    if cursor is not None:
        last_activity, last_id = cursors.decode_key(cursor, _RUN_KEY)
        query = query.where(tuple_(activity, col(Run.id)) < (last_activity, last_id))
    rows = db.exec(
        query.order_by(activity.desc(), col(Run.id).desc()).limit(limit + 1)
    ).all()
    next_cursor = None
    if len(rows) > limit:
        run, activity_at = rows[limit - 1]
        next_cursor = cursors.encode_key((activity_at, run.id))
    return schemas.RunPage(
        items=_run_views(db, [row for row, _ in rows[:limit]]),
        next_cursor=next_cursor,
    )


def _run(db: Session, run_id: UUID) -> Run:
    row = db.get(Run, run_id)
    if row is None:
        raise LookupError
    return row


def run_detail(db: Session, user_id: UUID, run_id: UUID) -> schemas.RunView:
    """Show a run to its starter, past or present actors, and oversight groups."""
    row = _run(db, run_id)
    if not visible(db, user_id, run_id):
        raise LookupError
    return _run_views(db, [row])[0]


def _status(
    run: Run, opened: Activation, handovers: Collection[int]
) -> Literal["open", "done", "stopped", "reverted", "handed_over"]:
    if opened.reverted_seq in handovers:
        return "handed_over"
    if opened.reverted_seq is not None:
        return "reverted"
    if opened.status == "closed":
        return "done"
    return "open" if run.status == "running" else "stopped"


def _handovers(
    db: Session, causes: Collection[tuple[UUID, int | None]]
) -> set[tuple[UUID, int]]:
    """Return which of these events gave a step to other people."""
    return {
        (event.run_id, event.seq)
        for event in db.exec(
            select(Event).where(
                tuple_(col(Event.run_id), col(Event.seq)).in_(causes),
                Event.type == "EscalationFired",
            )
        )
    }


def _causes(
    db: Session, activations: Iterable[Activation]
) -> dict[UUID, tuple[UUID, int | None]]:
    """Return the event that opened each step, before any handover.

    The people who took over read why the step opened, as those before them did.
    """
    causes = {a.id: (a.run_id, a.caused_by_seq) for a in activations}
    steps = {a.id: a.step_id for a in activations}
    while handed := _handovers(db, set(causes.values())):
        before = {
            (a.run_id, a.reverted_seq, a.step_id): (a.run_id, a.caused_by_seq)
            for a in db.exec(
                select(Activation).where(
                    tuple_(col(Activation.run_id), col(Activation.reverted_seq)).in_(
                        handed
                    )
                )
            )
        }
        causes = {
            opened: before.get((*cause, steps[opened]), cause)
            for opened, cause in causes.items()
        }
    return causes


def _next_escalation(
    activation: Activation, plan: Sequence[Handover | None]
) -> Literal["assign", "end"] | None:
    """Return what happens to an open step when its due date passes."""
    if activation.status != "open" or activation.escalation is None:
        return None
    return "end" if plan[activation.escalation] is None else "assign"


def _shortfall(activation: Activation) -> Literal["veto", "expired", "deadline"]:
    """Return why a step was not approved, or not finished."""
    if activation.outcome == "veto":
        return "veto"
    return "deadline" if activation.close_reason == "deadline" else "expired"


def _people(db: Session, ids: set[UUID]) -> dict[UUID, schemas.Person]:
    return {
        user.id: schemas.Person(id=user.id, display_name=user.display_name)
        for user in db.exec(select(User).where(col(User.id).in_(ids)))
    }


def _revert_events(db: Session, run_id: UUID) -> list[Event]:
    return list(
        db.exec(
            select(Event)
            .where(
                Event.run_id == run_id,
                col(Event.type).in_(("RunReverted", "RevertUndone")),
            )
            .order_by(col(Event.seq))
        )
    )


def _revert_views(
    db: Session,
    user_id: UUID,
    run: Run,
    document: Document,
    activations: Sequence[Activation],
    tasks: Sequence[Task],
    handovers: Collection[int],
) -> list[schemas.RevertView]:
    """Describe each revert to one reader, with the reason only if it concerns them."""
    events = _revert_events(db, run.id)
    if not events:
        return []
    names = {s.attrib["id"]: s.get("name") for s in steps_in_order(document)}
    people = _people(db, {event.actor_id for event in events if event.actor_id})
    undone = {e.payload["reverted_seq"]: e for e in events if e.type == "RevertUndone"}
    last = reverts.latest(events)
    ended = {str(a.id): _shortfall(a) for a in activations}
    admin = "Administrators" in effective_groups(db, user_id)
    reads_all = user_id == run.starter_id or _oversight(db, user_id)
    causes = _causes(db, activations)
    reopened = {
        causes[a.id][1]
        for a in activations
        for task in tasks
        if task.activation_id == a.id and task.actor_id == user_id
    }
    views = []
    for event in events:
        if event.type != "RunReverted":
            continue
        step = str(event.payload["target"])
        blocked = event.payload.get("blocked")
        cause = blocked if isinstance(blocked, dict) else {}
        blocked_step = cause.get("step")
        discarded = (
            reverts.discards(document, event, activations, tasks, handovers)
            if event is last
            else []
        )
        views.append(
            schemas.RevertView(
                by=people[event.actor_id] if event.actor_id else None,
                at=event.recorded_at,
                reason=event.payload["reason"]
                if reads_all or event.actor_id == user_id or event.seq in reopened
                else None,
                step_id=step,
                step_name=names[step],
                blocked_step_id=blocked_step,
                blocked_step_name=names[blocked_step] if blocked_step else None,
                blocked_outcome=ended[cause["activation_id"]] if cause else None,
                undone_by=people[undoing]
                if (entry := undone.get(event.seq)) and (undoing := entry.actor_id)
                else None,
                can_undo=event is last
                and run.status in ("running", "completed")
                and (admin or (event.actor_id == user_id and not discarded)),
                discards=discarded,
            )
        )
    return views


def progress(db: Session, user_id: UUID, run_id: UUID) -> schemas.RunProgress:
    """Show how far a run is to everyone who can see it (ADR-0123)."""
    run = db.exec(
        select(Run).where(Run.id == run_id).with_for_update(read=True)
    ).one_or_none()
    if run is None or not visible(db, user_id, run_id):
        raise LookupError
    document = parse_bpmn(
        db.get_one(DefinitionAsset, (run.definition_id, "process.bpmn")).content
    )
    names = {step.attrib["id"]: step.get("name") for step in steps_in_order(document)}
    order = {step: position for position, step in enumerate(names)}
    # Branches open at the same moment, so the flow decides between them.
    activations = sorted(
        db.exec(select(Activation).where(Activation.run_id == run_id)),
        key=lambda opened: (opened.activated_at, order[opened.step_id]),
    )
    tasks = db.exec(
        select(Task)
        .join(Activation, col(Activation.id) == col(Task.activation_id))
        .where(Activation.run_id == run_id)
        .order_by(col(Task.submitted_seq))
    ).all()
    people = _people(db, {task.actor_id for task in tasks})
    allowed = reverts.targets(document, run, activations, tasks, user_id)
    current = reverts.current(activations)
    # A way that goes back comes past again, so only the others say what follows.
    ahead = [
        way.opened.keys()
        for way in routes(
            document, {step: a.outcome for step, a in current.items() if a.outcome}
        )
        if way.back is None
    ]
    concerned = _concerned(db, run, activations, tasks, user_id, document)
    handovers = {
        seq
        for _, seq in _handovers(
            db, {(run.id, a.reverted_seq) for a in activations if a.reverted_seq}
        )
    }
    return schemas.RunProgress(
        items=[
            schemas.ActivationView(
                id=opened.id,
                step_id=opened.step_id,
                step_name=names[opened.step_id],
                status=_status(run, opened, handovers),
                activated_at=opened.activated_at,
                closed_at=opened.closed_at,
                deadline_at=opened.deadline_at,
                next_escalation=_next_escalation(
                    opened, strategies(document, opened.step_id)
                )
                if opened.reverted_seq is None and run.status == "running"
                else None,
                out_of_time=opened.close_reason == "deadline"
                and opened.outcome == "expired",
                waiting_on=sorted(
                    (
                        people[task.actor_id]
                        for task in tasks
                        if task.activation_id == opened.id and task.status == "waiting"
                    ),
                    key=lambda person: (person.display_name, person.id),
                ),
                done_by=[
                    schemas.Contributor(
                        **people[task.actor_id].model_dump(),
                        proxy=task.source == "proxy",
                        **_vote(task, user_id, concerned),
                    )
                    for task in tasks
                    if task.activation_id == opened.id and task.status == "submitted"
                ],
                tally=_tally(opened, tasks)
                if opened.id in concerned
                and completion_rule(document, opened.step_id)[0] == "quorum"
                else None,
                can_close=run.status == "running"
                and opened.status == "open"
                and opened.reverted_seq is None
                and user_id in (opened.closers or ()),
                undoes=allowed.get(opened.step_id)
                if opened.reverted_seq is None
                else None,
            )
            for opened in activations
        ],
        # A run that has ended reaches no further step.
        upcoming=[
            schemas.StepRef(
                id=step, name=name, certain=all(step in way for way in ahead)
            )
            for step, name in names.items()
            if run.status == "running"
            and step not in current
            and any(step in way for way in ahead)
        ],
        reverts=_revert_views(
            db, user_id, run, document, activations, tasks, handovers
        ),
        head_seq=run.head_seq,
    )


def _tally(activation: Activation, tasks: Iterable[Task]) -> schemas.Tally:
    """Count the answers to a vote."""
    votes = Counter(
        task.choice or task.status
        for task in tasks
        if task.activation_id == activation.id
    )
    return schemas.Tally(
        needed=activation.completion_result,
        approvals=votes["count"],
        blocks=votes["veto"],
        abstentions=votes["note"],
        waiting=votes["waiting"],
    )


def _opened_unapproved(
    db: Session,
    activations: Iterable[Activation],
    led: Mapping[UUID, Mapping[str, Mapping[str, Collection[str]]]],
) -> dict[UUID, UUID]:
    """Map each activation to the one without approval that led to it, if any.

    `led` has, for each run, the steps directly after each step and outcome.
    """
    activations = list(activations)
    causes = _causes(db, activations)
    sent_back: dict[tuple[UUID, int | None], object] = {
        (event.run_id, event.seq): event.payload.get("blocked")
        for event in db.exec(
            select(Event).where(
                tuple_(col(Event.run_id), col(Event.seq)).in_(set(causes.values())),
                Event.type == "RunReverted",
            )
        )
    }
    blocked = db.exec(
        select(Activation).where(
            col(Activation.run_id).in_({a.run_id for a in activations}),
            col(Activation.outcome).in_(("veto", "expired")),
        )
    ).all()
    found = {}
    for activation in activations:
        cause = sent_back.get(causes[activation.id])
        if isinstance(cause, dict):
            found[activation.id] = UUID(cause["activation_id"])
            continue
        for block in blocked:
            # Set aside together, or both still counting.
            if (block.run_id, block.reverted_seq) == (
                activation.run_id,
                activation.reverted_seq,
            ) and activation.step_id in led[block.run_id].get(block.step_id, {}).get(
                str(block.outcome), ()
            ):
                found[activation.id] = block.id
    return found


def _vote(task: Task, user_id: UUID, concerned: set[UUID]) -> dict[str, Any]:
    """Return how someone voted, and why, if the user may know."""
    if task.actor_id != user_id and task.activation_id not in concerned:
        return {"choice": None, "reason": None}
    # The reason of a proxy approval is for the events only (ADR-0123).
    reason = None if task.choice == "count" else task.reason
    return {"choice": task.choice, "reason": reason}


def _concerned(
    db: Session,
    run: Run,
    activations: Sequence[Activation],
    tasks: Sequence[Task],
    user_id: UUID,
    document: Document,
) -> set[UUID]:
    """Return the activations of which the user may know the votes."""
    if user_id == run.starter_id or _oversight(db, user_id):
        return {activation.id for activation in activations}
    mine = {task.activation_id for task in tasks if task.actor_id == user_id}
    led = _opened_unapproved(db, activations, {run.id: led_to(document)})
    closing = {a.id for a in activations if user_id in (a.closers or ())}
    steps = {activation.id: activation.step_id for activation in activations}
    # A vote that starts again does not tell the voters how the others voted.
    return closing | {
        before
        for opened, before in led.items()
        if opened in mine and steps[opened] != steps[before]
    }


def _unapproved(
    db: Session,
    rows: Sequence[tuple[Task, Activation, Run]],
    labels: Mapping[tuple[UUID, str], "_Label"],
) -> dict[UUID, schemas.Unapproved]:
    """Describe the step without approval that led to each activation."""
    after = {
        run.id: {
            step: label.led_to
            for (definition_id, step), label in labels.items()
            if definition_id == run.definition_id
        }
        for _, _, run in rows
    }
    led = _opened_unapproved(db, [activation for _, activation, _ in rows], after)
    definitions = {activation.id: run.definition_id for _, activation, run in rows}
    steps = {activation.id: activation.step_id for _, activation, _ in rows}
    before = {
        activation.id: activation
        for activation in db.exec(
            select(Activation).where(col(Activation.id).in_(led.values()))
        )
    }
    answers: dict[UUID, list[schemas.Answer]] = defaultdict(list)
    for task, user in db.exec(
        select(Task, User)
        .join(User, col(User.id) == col(Task.actor_id))
        .where(
            col(Task.activation_id).in_(before),
            col(Task.choice).in_(("veto", "note")),
        )
        .order_by(col(Task.submitted_seq))
    ):
        answers[task.activation_id].append(
            schemas.Answer(
                by=schemas.Person(id=user.id, display_name=user.display_name),
                choice=schemas.Vote(str(task.choice)),
                reason=task.reason,
            )
        )
    return {
        opened: schemas.Unapproved(
            step_id=before[source].step_id,
            step_name=labels[definitions[opened], before[source].step_id].name,
            outcome=_shortfall(before[source]),
            # The same people vote again, and do not see how the others voted.
            answers=[] if steps[opened] == before[source].step_id else answers[source],
        )
        for opened, source in led.items()
    }


def _returns(
    db: Session, rows: Sequence[tuple[Task, Activation, Run]]
) -> dict[UUID, schemas.Returned]:
    """Describe the reverts that opened these activations again, by activation."""
    causes = _causes(db, [activation for _, activation, _ in rows])
    events = db.exec(
        select(Event).where(
            tuple_(col(Event.run_id), col(Event.seq)).in_(set(causes.values())),
            Event.type == "RunReverted",
        )
    ).all()
    people = _people(db, {event.actor_id for event in events if event.actor_id})
    returned = {
        (event.run_id, event.seq): schemas.Returned(
            by=people[event.actor_id],
            at=event.recorded_at,
            reason=str(event.payload["reason"]),
        )
        for event in events
        if event.actor_id
    }
    return {
        opened: returned[cause] for opened, cause in causes.items() if cause in returned
    }


def run_tasks(
    db: Session, user_id: UUID, run_id: UUID, limit: int, cursor: str | None
) -> schemas.RunTaskList:
    """List one page of a run's open tasks and their assignees, for oversight.

    Administrators also get the people each form may name, because they can record
    a submission for the assigned person (ADR-0083, ADR-0092).
    """
    _run(db, run_id)
    if not _oversight(db, user_id):
        raise LookupError
    query = _TASKS.where(
        Run.id == run_id,
        col(Task.status) == "waiting",
        col(Activation.status) == "open",
    )
    if cursor is not None:
        query = query.where(_after(cursors.decode(cursor)))
    rows = db.exec(query.order_by(*_BY_DEADLINE).limit(limit + 1)).all()
    page = rows[:limit]
    people = {
        user.id: user
        for user in db.exec(
            select(User).where(col(User.id).in_({task.actor_id for task, _, _ in page}))
        )
    }
    views = _task_views(db, page)
    offered: dict[str, dict[str, list[schemas.Person]]] = {}
    if "Administrators" in effective_groups(db, user_id):
        for (_, activation, run), view in zip(page, views, strict=True):
            if activation.step_id not in offered:
                offered[activation.step_id] = candidates(
                    db, run.definition_id, view.form
                )
    return schemas.RunTaskList(
        items=[
            schemas.RunTaskView(
                **view.model_dump(exclude={"candidates"}),
                candidates=offered.get(view.step_id, {}),
                actor=schemas.Person(
                    id=task.actor_id,
                    display_name=people[task.actor_id].display_name,
                ),
            )
            for (task, _, _), view in zip(page, views, strict=True)
        ],
        next_cursor=_task_cursor(rows, limit),
    )


def events(
    db: Session, user_id: UUID, run_id: UUID, after_seq: int, limit: int
) -> schemas.EventPage:
    """Return events strictly after the supplied sequence number."""
    if _run(db, run_id).starter_id != user_id and not _oversight(db, user_id):
        raise LookupError
    rows = db.exec(
        select(Event, Definition.version)
        .join(Definition)
        .where(Event.run_id == run_id, Event.seq > after_seq)
        .order_by(col(Event.seq))
        .limit(limit + 1)
    ).all()
    return schemas.EventPage(
        items=[
            schemas.EventView(**row.model_dump(), definition_version=version)
            for row, version in rows[:limit]
        ],
        next_seq=rows[limit - 1][0].seq if len(rows) > limit else None,
    )


class _Label(NamedTuple):
    """What the definition says about a step or an end point."""

    name: str | None
    text: Mapping[str, str] = {}
    inputs: Sequence[schemas.InputRef] = ()
    can_block: bool = False
    can_abstain: bool = False
    # The steps directly after it, for each outcome without approval.
    led_to: Mapping[str, Collection[str]] = {}
    time_zone: str | None = None
    strategies: Sequence[Handover | None] = ()


def _definitions(
    db: Session, ids: set[UUID]
) -> tuple[
    dict[UUID, dict[str, dict[str, object]]],
    dict[tuple[UUID, str], _Label],
]:
    """Read forms, labels and declared inputs from the pinned definitions.

    The labels of steps and of end points are keyed by definition and ID.
    """
    forms = {}
    labels: dict[tuple[UUID, str], _Label] = {}
    for definition_id, content in db.exec(
        select(DefinitionAsset.definition_id, DefinitionAsset.content).where(
            DefinitionAsset.path == "process.bpmn",
            col(DefinitionAsset.definition_id).in_(ids),
        )
    ):
        doc = parse_bpmn(content)
        forms[definition_id] = task_forms(doc)
        for end in doc.process.findall(f"{{{BPMN}}}endEvent"):
            labels[definition_id, end.attrib["id"]] = _Label(end.get("name"))
        led = led_to(doc)
        for step in doc.process.findall(f"{{{BPMN}}}userTask"):
            extensions = f"{{{BPMN}}}extensionElements/{{{PW}}}"
            label = step.find(extensions + "label")
            labels[definition_id, step.attrib["id"]] = _Label(
                step.get("name"),
                label.attrib if label is not None else {},
                [
                    schemas.InputRef(step=ref.attrib["step"], field=ref.attrib["field"])
                    for ref in step.findall(extensions + "input")
                ],
                allows(doc, step.attrib["id"], "veto"),
                allows(doc, step.attrib["id"], "note"),
                led.get(step.attrib["id"], {}),
                time_zone(doc),
                strategies(doc, step.attrib["id"]),
            )
    return forms, labels


def _task_views(
    db: Session, rows: Sequence[tuple[Task, Activation, Run]]
) -> list[schemas.TaskView]:
    forms, labels = _definitions(db, {run.definition_id for _, _, run in rows})
    returns = _returns(db, rows)
    unapproved = _unapproved(db, rows, labels)
    handovers = _handovers(db, {(run.id, a.caused_by_seq) for _, a, run in rows})
    views = []
    for task, activation, run in rows:
        label = labels[run.definition_id, activation.step_id]
        views.append(
            schemas.TaskView(
                step_name=label.name,
                action_label=label.text.get("action"),
                done_label=label.text.get("done"),
                id=task.id,
                run_id=run.id,
                activation_id=activation.id,
                step_id=activation.step_id,
                status=task.status,
                deadline_at=activation.deadline_at,
                next_escalation=_next_escalation(activation, label.strategies)
                if task.status == "waiting"
                else None,
                handed_over=(run.id, activation.caused_by_seq) in handovers,
                head_seq=run.head_seq,
                form=with_defaults(
                    forms[run.definition_id].get(activation.step_id),
                    activation.date_defaults,
                ),
                time_zone=label.time_zone,
                inputs=list(label.inputs),
                returned=returns.get(activation.id),
                unapproved=unapproved.get(activation.id),
                can_block=label.can_block,
                can_abstain=label.can_abstain,
            )
        )
    return views


_TASKS = select(Task, Activation, Run).select_from(Task).join(Activation).join(Run)

# Soonest deadline first, unset deadlines last, then start time, then task ID.
_BY_DEADLINE = (
    col(Activation.deadline_at).asc().nulls_last(),
    col(Activation.activated_at),
    col(Task.id),
)


def _after(position: cursors.TaskPosition) -> ColumnElement[bool]:
    """Keep the tasks that sort after a cursor's position in `_BY_DEADLINE`."""
    later = tuple_(col(Activation.activated_at), col(Task.id)) > (
        position.activated_at,
        position.task_id,
    )
    deadline = col(Activation.deadline_at)
    if position.deadline_at is None:
        return and_(deadline.is_(None), later)
    return or_(
        deadline.is_(None),
        deadline > position.deadline_at,
        and_(deadline == position.deadline_at, later),
    )


def _task_cursor(
    rows: Sequence[tuple[Task, Activation, Run]], limit: int
) -> str | None:
    """Name the last task of a full page, so the next page starts after it."""
    if len(rows) <= limit:
        return None
    task, activation, _ = rows[limit - 1]
    return cursors.encode(
        cursors.TaskPosition(activation.deadline_at, activation.activated_at, task.id)
    )


def tasks(
    db: Session,
    user_id: UUID,
    limit: int,
    cursor: str | None,
    run_id: UUID | None = None,
) -> schemas.TaskPage:
    """List only the caller’s waiting tasks, soonest deadline first.

    Raises:
        ValueError: The cursor is not one that a previous page returned.
    """
    query = _TASKS.where(Task.actor_id == user_id, col(Task.status) == "waiting")
    if run_id is not None:
        query = query.where(Run.id == run_id)
    if cursor is not None:
        query = query.where(_after(cursors.decode(cursor)))
    rows = db.exec(query.order_by(*_BY_DEADLINE).limit(limit + 1)).all()
    return schemas.TaskPage(
        items=_task_views(db, rows[:limit]),
        next_cursor=_task_cursor(rows, limit),
    )


def run_of_vote(db: Session, user_id: UUID, activation_id: UUID) -> UUID:
    """Return the run of an activation that the user can see.

    Raises:
        LookupError: The activation does not exist, or the user cannot see its run.
    """
    activation = db.get(Activation, activation_id)
    if activation is None or not visible(db, user_id, activation.run_id):
        raise LookupError
    return activation.run_id


def open_votes(
    db: Session, user_id: UUID, limit: int, cursor: str | None
) -> schemas.OpenVotePage:
    """List the open votes that the caller may close, oldest first (ADR-0129).

    Raises:
        ValueError: The cursor is not one that a previous page returned.
    """
    order = (col(Activation.activated_at), col(Activation.id))
    query = (
        select(Activation, Run)
        .join(Run)
        .where(
            closes(user_id),
            Activation.status == "open",
            col(Activation.reverted_seq).is_(None),
            Run.status == "running",
        )
    )
    if cursor is not None:
        query = query.where(tuple_(*order) > cursors.decode_key(cursor, _RUN_KEY))
    rows = db.exec(query.order_by(*order).limit(limit + 1)).all()
    page = rows[:limit]
    _, labels = _definitions(db, {run.definition_id for _, run in page})
    tasks = db.exec(
        select(Task).where(col(Task.activation_id).in_([a.id for a, _ in page]))
    ).all()
    last = page[-1][0] if len(rows) > limit else None
    return schemas.OpenVotePage(
        items=[
            schemas.OpenVote(
                activation_id=vote.id,
                run_id=run.id,
                head_seq=run.head_seq,
                step_id=vote.step_id,
                step_name=labels[run.definition_id, vote.step_id].name,
                activated_at=vote.activated_at,
                deadline_at=vote.deadline_at,
                next_escalation=_next_escalation(
                    vote, labels[run.definition_id, vote.step_id].strategies
                ),
                tally=_tally(vote, tasks),
            )
            for vote, run in page
        ],
        next_cursor=cursors.encode_key((last.activated_at, last.id)) if last else None,
    )


def _pool_people(
    db: Session, definition_id: UUID, participant: str
) -> list[schemas.Person]:
    """Name the active members of one declared pool, in the order of their names."""
    ids = active_members(db, definition_id, participant)
    people = select(User).where(col(User.id).in_(ids))
    return [
        schemas.Person(id=user.id, display_name=user.display_name)
        for user in db.exec(people.order_by(col(User.display_name), col(User.id)))
    ]


def candidates(
    db: Session, definition_id: UUID, form: dict[str, object] | None
) -> dict[str, list[schemas.Person]]:
    """Offer each people field the members of its pool (ADR-0092).

    A lead field offers the same people as its sibling pool field. Deploy checks
    guarantee that the sibling exists.
    """
    properties = form.get("properties") if form else None
    if not isinstance(properties, dict):
        return {}
    offered: dict[str, list[schemas.Person]] = {}
    for field, prop in properties.items():
        pool = prop.get(POOL) if isinstance(prop, dict) else None
        if isinstance(pool, str):
            offered[field] = _pool_people(db, definition_id, pool)
    for field, prop in properties.items():
        if isinstance(prop, dict) and isinstance(prop.get(PERSON), str):
            offered[field] = offered[prop[PERSON]]
    return offered


def task_detail(db: Session, user_id: UUID, task_id: UUID) -> schemas.TaskView:
    """Show an assignment, its pinned form and the people it may name, to the actor."""
    row = db.exec(_TASKS.where(Task.id == task_id)).one_or_none()
    if row is None:
        raise LookupError
    if row[0].actor_id != user_id:
        raise LookupError
    view = _task_views(db, [row])[0]
    offered = candidates(db, row[2].definition_id, view.form)
    return view.model_copy(update={"candidates": offered})
