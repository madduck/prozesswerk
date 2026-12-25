"""Read checklist projections with the caller’s current permissions."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlmodel import Session, select

from prozesswerk import schemas
from prozesswerk.db.definitions import Definition, DefinitionAsset
from prozesswerk.db.identity import Group, GroupMembership, Source, User
from prozesswerk.db.runs import Activation, Event, Run, Task
from prozesswerk.processes import cursors, queries
from prozesswerk.processes.cursors import TaskPosition

NOW = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def work(session: Session) -> tuple[Run, Task, Task]:
    """Store two assignments on one version and a second run for the starter."""
    starter, actor = User(display_name="Starter"), User(display_name="Actor")
    session.add_all([starter, actor])
    session.flush()
    definition = Definition(
        name="checklist",
        version=1,
        bundle_hash="a" * 64,
        deployed_by=starter.id,
        deployed_at=NOW,
    )
    session.add(definition)
    session.flush()
    session.add(
        DefinitionAsset(
            definition_id=definition.id,
            path="process.bpmn",
            sha256="b" * 64,
            content=Path("examples/team-signoff/bundle/process.bpmn").read_bytes(),
        )
    )
    run = Run(
        definition_id=definition.id,
        starter_id=starter.id,
        status="running",
        head_seq=2,
        started_at=NOW,
    )
    session.add_all(
        [
            run,
            Run(
                definition_id=definition.id,
                starter_id=starter.id,
                status="running",
                head_seq=0,
                started_at=NOW + timedelta(seconds=1),
            ),
        ]
    )
    session.flush()
    for seq, name in enumerate(("RunStarted", "StepActivated"), 1):
        session.add(
            Event(
                run_id=run.id,
                definition_id=definition.id,
                seq=seq,
                type=name,
                recorded_at=NOW + timedelta(seconds=seq),
                payload={"schema_version": 1},
            )
        )
    assignments = []
    for index, step in enumerate(("draft", "signoff"), 1):
        activation = Activation(
            run_id=run.id,
            step_id=step,
            status="open",
            participant="author",
            completion_expr="one",
            completion_result=1,
            activated_at=NOW,
        )
        session.add(activation)
        session.flush()
        task = Task(
            id=UUID(int=index),
            activation_id=activation.id,
            actor_id=actor.id,
            status="waiting",
            created_seq=2,
        )
        session.add(task)
        assignments.append(task)
    session.flush()
    return run, assignments[0], assignments[1]


def test_run_cursor_survives_archiving(
    session: Session, work: tuple[Run, Task, Task]
) -> None:
    run, _, _ = work
    page = queries.runs(session, run.starter_id, 1, None)
    assert page.items[0].id == run.id
    run.status = "archived"
    session.flush()
    rest = queries.runs(session, run.starter_id, 1, page.next_cursor)
    assert [view.id for view in rest.items] != [run.id]
    assert len(rest.items) == 1


@pytest.mark.story("US-DIS-01")
def test_runs_filtered_by_status_page_without_gaps(
    session: Session, work: tuple[Run, Task, Task]
) -> None:
    """Each page is full of matching runs, whatever lies between them."""
    run, _, _ = work
    states = ["completed", "cancelled", "completed", "archived"]
    added = [
        Run(
            definition_id=run.definition_id,
            starter_id=run.starter_id,
            status=status,
            head_seq=0,
            started_at=NOW + timedelta(hours=hour),
            completed_at=NOW if status == "completed" else None,
        )
        for hour, status in enumerate(states, 1)
    ]
    session.add_all(added)
    session.flush()

    def listed(status: schemas.RunStatus, cursor: str | None = None) -> schemas.RunPage:
        return queries.runs(session, run.starter_id, 1, cursor, status=[status])

    first = listed(schemas.RunStatus.COMPLETED)
    second = listed(schemas.RunStatus.COMPLETED, first.next_cursor)
    assert [first.items[0].id, second.items[0].id] == [added[2].id, added[0].id]
    assert second.next_cursor is None
    current = queries.runs(
        session,
        run.starter_id,
        50,
        None,
        status=[schemas.RunStatus.RUNNING, schemas.RunStatus.CANCELLED],
    )
    assert [view.status for view in current.items] == ["cancelled"] + ["running"] * 2


@pytest.mark.story("US-RUN-14")
def test_run_visibility_and_paging(
    session: Session, work: tuple[Run, Task, Task]
) -> None:
    run, first, second = work
    actor = [schemas.Person(id=first.actor_id, display_name="Actor")]
    page = queries.runs(session, run.starter_id, 1, None)
    assert page.next_cursor is not None
    assert page.items[0].active_steps == [
        schemas.ActiveStep(id="draft", name="Draft", waiting_on=actor),
        schemas.ActiveStep(id="signoff", name="Sign-off", waiting_on=actor),
    ]
    other = queries.runs(session, run.starter_id, 1, page.next_cursor)
    assert other.next_cursor is None
    assert other.items[0].active_steps == []
    first.status = second.status = "cancelled"
    session.flush()
    # Open steps stay listed, but only waiting tasks name an actor.
    (shown,) = queries.runs(session, first.actor_id, 10, None).items
    assert [step.waiting_on for step in shown.active_steps] == [[], []]
    assert queries.run_detail(session, first.actor_id, run.id) == shown
    with pytest.raises(ValueError):
        queries.runs(session, first.actor_id, 1, str(other.items[0].id))
    with pytest.raises(LookupError):
        queries.run_detail(session, first.actor_id, other.items[0].id)
    with pytest.raises(LookupError):
        queries.run_detail(session, first.actor_id, uuid4())


def test_waiting_assignments_and_forms(
    session: Session, work: tuple[Run, Task, Task]
) -> None:
    run, first, second = work
    actor = first.actor_id
    page = queries.tasks(session, actor, 1, None)
    assert page.next_cursor == cursors.encode(TaskPosition(None, NOW, first.id))
    view = queries.task_detail(session, actor, first.id)
    assert page.items == [view]
    assert (view.run_id, view.step_id, view.head_seq) == (run.id, "draft", 2)
    assert view.form and view.form["required"] == ["summary"]
    assert (view.step_name, view.action_label, view.done_label) == (
        "Draft",
        "Draft done",
        "Drafted",
    )
    signoff = queries.task_detail(session, actor, second.id)
    assert signoff.action_label == "Sign off" and signoff.form is None
    assert view.inputs == []
    assert signoff.inputs == [schemas.InputRef(step="draft", field="summary")]
    last = queries.tasks(session, actor, 1, page.next_cursor)
    assert last.next_cursor is None
    assert last.items[0].id == second.id
    assert last.items[0].form is None
    first.status = "cancelled"
    session.flush()
    assert queries.tasks(session, actor, 10, None) == last
    assert not queries.tasks(session, run.starter_id, 10, None).items
    # A cursor names a position, so a cancelled task still leads to the next page.
    after_first = queries.tasks(session, actor, 1, page.next_cursor)
    assert [item.id for item in after_first.items] == [second.id]
    assert not queries.tasks(session, run.starter_id, 1, page.next_cursor).items
    with pytest.raises(LookupError):
        queries.task_detail(session, run.starter_id, second.id)
    with pytest.raises(LookupError):
        queries.task_detail(session, actor, uuid4())


def test_tasks_filtered_by_run(session: Session, work: tuple[Run, Task, Task]) -> None:
    run, first, second = work
    actor = first.actor_id
    other = session.exec(select(Run).where(Run.id != run.id)).one()
    activation = Activation(
        run_id=other.id,
        step_id="draft",
        status="open",
        participant="author",
        completion_expr="one",
        completion_result=1,
        activated_at=NOW,
    )
    session.add(activation)
    session.flush()
    elsewhere = Task(
        activation_id=activation.id, actor_id=actor, status="waiting", created_seq=0
    )
    session.add(elsewhere)
    session.flush()
    assert len(queries.tasks(session, actor, 10, None).items) == 3
    page = queries.tasks(session, actor, 1, None, run.id)
    assert [item.id for item in page.items] == [first.id]
    rest = queries.tasks(session, actor, 10, page.next_cursor, run.id)
    assert [item.id for item in rest.items] == [second.id]
    assert [i.id for i in queries.tasks(session, actor, 10, None, other.id).items] == [
        elsewhere.id
    ]
    elsewhere_cursor = cursors.encode(TaskPosition(None, NOW, elsewhere.id))
    after_elsewhere = queries.tasks(session, actor, 10, elsewhere_cursor, run.id)
    assert [item.id for item in after_elsewhere.items] == [
        task.id for task in (first, second) if task.id > elsewhere.id
    ]
    # Unknown and invisible runs look the same: an empty page, never an error.
    assert not queries.tasks(session, actor, 10, None, uuid4()).items
    assert not queries.tasks(session, run.starter_id, 10, None, run.id).items


def test_events(session: Session, work: tuple[Run, Task, Task]) -> None:
    run, task, _ = work
    with pytest.raises(LookupError):
        queries.events(session, task.actor_id, run.id, 0, 1)
    with pytest.raises(LookupError):
        queries.events(session, run.starter_id, uuid4(), 0, 1)
    page = queries.events(session, run.starter_id, run.id, 0, 1)
    assert page.next_seq == 1
    assert page.items[0].payload == {"schema_version": 1}
    last = queries.events(session, run.starter_id, run.id, page.next_seq, 1)
    assert [event.seq for event in last.items] == [2]
    assert last.next_seq is None


@pytest.mark.parametrize("name", ["Administrators", "Auditors"])
def test_oversight(session: Session, work: tuple[Run, Task, Task], name: str) -> None:
    run, task, _ = work
    user = User(display_name="Observer")
    group = session.exec(select(Group).where(Group.name == name)).one_or_none()
    if group is None:
        group = Group(name=name)
        session.add(group)
    session.add(user)
    session.flush()
    session.add(
        GroupMembership(user_id=user.id, group_id=group.id, source=Source.local)
    )
    session.flush()
    assert len(queries.runs(session, user.id, 10, None).items) == 2
    assert queries.run_detail(session, user.id, run.id).id == run.id
    assert len(queries.events(session, user.id, run.id, 0, 10).items) == 2
    with pytest.raises(LookupError):
        queries.task_detail(session, user.id, task.id)
