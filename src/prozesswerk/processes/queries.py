"""Read checklist projections and event metadata without loading form values."""

from collections import defaultdict
from collections.abc import Collection, Sequence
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
from ..db.runs import Activation, Event, Run, RunAppointee, Task
from . import cursors
from .bpmn import BPMN, PW, parse_bpmn
from .execution import active_members
from .forms import PERSON, POOL, task_forms, with_defaults
from .graph import steps_in_order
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
    return (
        (col(Run.starter_id) == user_id)
        | col(Run.id).in_(assigned)
        | col(Run.id).in_(named)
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
        .where(col(Activation.run_id).in_(running), Activation.status == "open")
        .order_by(Activation.step_id, User.display_name, col(User.id))
    ):
        step = steps[activation.run_id].setdefault(
            activation.step_id,
            schemas.ActiveStep(
                id=activation.step_id,
                name=labels[definitions[activation.run_id], activation.step_id][0],
                waiting_on=[],
            ),
        )
        if user is not None:
            step.waiting_on.append(
                schemas.Person(id=user.id, display_name=user.display_name)
            )
    return [
        schemas.RunView(**row.model_dump(), active_steps=list(steps[row.id].values()))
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


def progress(db: Session, user_id: UUID, run_id: UUID) -> schemas.RunProgress:
    """Show how far a run is to everyone who can see it (ADR-0123)."""
    run = db.exec(
        select(Run).where(Run.id == run_id).with_for_update(read=True)
    ).one_or_none()
    if run is None or not visible(db, user_id, run_id):
        raise LookupError
    xml = db.get_one(DefinitionAsset, (run.definition_id, "process.bpmn")).content
    names = {
        step.attrib["id"]: step.get("name") for step in steps_in_order(parse_bpmn(xml))
    }
    waiting: dict[UUID, list[schemas.Person]] = defaultdict(list)
    done: dict[UUID, list[schemas.Contributor]] = defaultdict(list)
    for task, user in db.exec(
        select(Task, User)
        .join(Activation, col(Activation.id) == Task.activation_id)
        .join(User, col(User.id) == Task.actor_id)
        .where(Activation.run_id == run_id)
        .order_by(col(Task.submitted_seq).asc(), col(User.display_name), col(User.id))
    ):
        if task.status == "submitted":
            done[task.activation_id].append(
                schemas.Contributor(
                    id=user.id,
                    display_name=user.display_name,
                    proxy=task.source == "proxy",
                )
            )
        elif task.status == "waiting":
            waiting[task.activation_id].append(
                schemas.Person(id=user.id, display_name=user.display_name)
            )
    order = {step: position for position, step in enumerate(names)}
    # Branches open at the same moment, so the flow decides between them.
    activations = sorted(
        db.exec(select(Activation).where(Activation.run_id == run_id)),
        key=lambda opened: (opened.activated_at, order[opened.step_id]),
    )
    running = run.status == "running"
    reached = {opened.step_id for opened in activations}
    return schemas.RunProgress(
        items=[
            schemas.ActivationView(
                id=opened.id,
                step_id=opened.step_id,
                step_name=names[opened.step_id],
                status="done"
                if opened.status == "closed"
                else "open"
                if running
                else "stopped",
                activated_at=opened.activated_at,
                closed_at=opened.closed_at,
                deadline_at=opened.deadline_at,
                waiting_on=waiting[opened.id],
                done_by=done[opened.id],
            )
            for opened in activations
        ],
        # A run that has ended reaches no further step.
        upcoming=[
            schemas.StepRef(id=step, name=name)
            for step, name in names.items()
            if running and step not in reached
        ],
        head_seq=run.head_seq,
    )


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


def _definitions(
    db: Session, ids: set[UUID]
) -> tuple[
    dict[UUID, dict[str, dict[str, object]]],
    dict[tuple[UUID, str], tuple[str | None, dict[str, str], list[schemas.InputRef]]],
]:
    """Read forms, step labels and declared inputs from the pinned definitions."""
    forms = {}
    labels = {}
    for definition_id, content in db.exec(
        select(DefinitionAsset.definition_id, DefinitionAsset.content).where(
            DefinitionAsset.path == "process.bpmn",
            col(DefinitionAsset.definition_id).in_(ids),
        )
    ):
        doc = parse_bpmn(content)
        forms[definition_id] = task_forms(doc)
        for step in doc.process.findall(f"{{{BPMN}}}userTask"):
            extensions = f"{{{BPMN}}}extensionElements/{{{PW}}}"
            label = step.find(extensions + "label")
            labels[definition_id, step.attrib["id"]] = (
                step.get("name"),
                label.attrib if label is not None else {},
                [
                    schemas.InputRef(step=ref.attrib["step"], field=ref.attrib["field"])
                    for ref in step.findall(extensions + "input")
                ],
            )
    return forms, labels


def _task_views(
    db: Session, rows: Sequence[tuple[Task, Activation, Run]]
) -> list[schemas.TaskView]:
    forms, labels = _definitions(db, {run.definition_id for _, _, run in rows})
    views = []
    for task, activation, run in rows:
        name, text, inputs = labels[run.definition_id, activation.step_id]
        views.append(
            schemas.TaskView(
                step_name=name,
                action_label=text.get("action"),
                done_label=text.get("done"),
                id=task.id,
                run_id=run.id,
                activation_id=activation.id,
                step_id=activation.step_id,
                status=task.status,
                deadline_at=activation.deadline_at,
                head_seq=run.head_seq,
                form=with_defaults(
                    forms[run.definition_id].get(activation.step_id),
                    activation.date_defaults,
                ),
                inputs=inputs,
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
