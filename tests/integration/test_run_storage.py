"""Check checklist storage and separation of form values from events."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlmodel import Session

from prozesswerk.db.definitions import Definition
from prozesswerk.db.identity import User
from prozesswerk.db.runs import Activation, DataRecord, Event, Run, Task

NOW = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def run(session: Session) -> Run:
    """Store a run pinned to one deployed version."""
    user = User(display_name="Starter")
    session.add(user)
    session.flush()
    definition = Definition(
        name="checklist",
        version=1,
        bundle_hash="a" * 64,
        deployed_by=user.id,
        deployed_at=NOW,
    )
    session.add(definition)
    session.flush()
    row = Run(
        definition_id=definition.id,
        starter_id=user.id,
        status="running",
        head_seq=1,
        started_at=NOW,
    )
    session.add(row)
    session.flush()
    session.add(
        Event(
            run_id=row.id,
            seq=1,
            type="RunStarted",
            definition_id=definition.id,
            actor_id=user.id,
            recorded_at=NOW,
            payload={"schema_version": 1},
        )
    )
    session.flush()
    return row


def test_submission(session: Session, run: Run) -> None:
    activation = Activation(
        run_id=run.id,
        step_id="prepare",
        caused_by_seq=1,
        status="open",
        participant="author",
        completion_expr="one",
        completion_result=1,
        activated_at=NOW,
    )
    session.add(activation)
    session.flush()
    task = Task(
        activation_id=activation.id,
        actor_id=run.starter_id,
        status="waiting",
        created_seq=2,
    )
    record = DataRecord(
        run_id=run.id,
        kind="form_submission",
        body={"title": "Draft"},
        schema_version=1,
        created_seq=3,
        created_at=NOW,
    )
    session.add_all([task, record])
    session.flush()
    for seq, name in enumerate(
        (
            "StepActivated",
            "TaskSubmitted",
            "ActivationClosed",
            "StepCompleted",
            "RunCompleted",
        ),
        2,
    ):
        payload: dict[str, object] = {"schema_version": 1}
        if name == "TaskSubmitted":
            payload["data_ref"] = str(record.id)
        session.add(
            Event(
                run_id=run.id,
                seq=seq,
                type=name,
                definition_id=run.definition_id,
                recorded_at=NOW,
                payload=payload,
            )
        )
    task.status = "submitted"
    task.choice = "count"
    task.source = "self"
    task.submitted_by_id = task.actor_id
    task.data_ref = record.id
    task.submitted_seq = 3
    task.closed_seq = 5
    activation.count_total = 1
    activation.status = "closed"
    activation.close_reason = "completion"
    activation.outcome = "ok"
    activation.closed_at = NOW
    run.head_seq = 6
    run.status = "completed"
    run.completed_at = NOW
    session.flush()
    session.expire_all()
    event = session.get(Event, (run.id, 3))
    assert event is not None
    assert event.payload == {"schema_version": 1, "data_ref": str(task.data_ref)}
    assert task.data_ref == record.id
    assert record.body == {"title": "Draft"}
    assert activation.count_total == 1
    assert run.completed_at == NOW


def test_unique_open_work(session: Session, run: Run) -> None:
    def step() -> Activation:
        return Activation(
            run_id=run.id,
            step_id="prepare",
            caused_by_seq=1,
            status="open",
            participant="author",
            completion_expr="one",
            completion_result=1,
            activated_at=NOW,
        )

    activation = step()
    session.add(activation)
    session.flush()
    with pytest.raises(IntegrityError), session.begin_nested():
        session.add(step())
        session.flush()
    task = Task(
        activation_id=activation.id,
        actor_id=run.starter_id,
        status="waiting",
        created_seq=2,
    )
    session.add(task)
    session.flush()
    with pytest.raises(IntegrityError), session.begin_nested():
        session.add(
            Task(
                activation_id=activation.id,
                actor_id=task.actor_id,
                status="waiting",
                created_seq=2,
            )
        )
        session.flush()
    with pytest.raises(IntegrityError), session.begin_nested():
        task.status = "submitted"
        session.flush()
    with pytest.raises(IntegrityError), session.begin_nested():
        activation.status = "closed"
        session.flush()


def test_downgrade_preserves_history(session: Session, run: Run) -> None:
    config = Config("alembic.ini")
    with (
        pytest.raises(DBAPIError, match="Cannot drop stored runs"),
        session.begin_nested(),
    ):
        config.attributes["connection"] = session.connection()
        command.downgrade(config, "0013")
    assert session.get(Event, (run.id, 1)) is not None


def test_downgrade_refuses_stored_deadlines(session: Session, run: Run) -> None:
    session.add(
        Activation(
            run_id=run.id,
            step_id="prepare",
            caused_by_seq=1,
            status="open",
            participant="author",
            completion_expr="one",
            completion_result=1,
            activated_at=NOW,
            deadline_at=NOW,
        )
    )
    session.flush()
    config = Config("alembic.ini")
    with (
        pytest.raises(DBAPIError, match="Cannot drop activation deadlines"),
        session.begin_nested(),
    ):
        config.attributes["connection"] = session.connection()
        command.downgrade(config, "0030")
    assert "deadline_at" in {
        column["name"]
        for column in inspect(session.connection()).get_columns("activation")
    }


def test_downgrade_runs_without_deadlines(session: Session, run: Run) -> None:
    session.add(
        Activation(
            run_id=run.id,
            step_id="prepare",
            caused_by_seq=1,
            status="open",
            participant="author",
            completion_expr="one",
            completion_result=1,
            activated_at=NOW,
        )
    )
    session.flush()
    config = Config("alembic.ini")
    config.attributes["connection"] = session.connection()
    command.downgrade(config, "0030")
    assert "deadline_at" not in {
        column["name"]
        for column in inspect(session.connection()).get_columns("activation")
    }


def test_pinned_definition(session: Session, run: Run) -> None:
    with pytest.raises(IntegrityError), session.begin_nested():
        run.definition_id = uuid4()
        session.flush()


@pytest.mark.parametrize(
    "seq,name,payload",
    [
        (1, "RunStarted", {"schema_version": 1}),
        (2, "Unknown", {"schema_version": 1}),
        (2, "StepActivated", {}),
    ],
)
def test_invalid_event(
    session: Session, run: Run, seq: int, name: str, payload: dict[str, object]
) -> None:
    with pytest.raises(IntegrityError), session.begin_nested():
        session.add(
            Event(
                run_id=run.id,
                seq=seq,
                type=name,
                definition_id=run.definition_id,
                recorded_at=NOW,
                payload=payload,
            )
        )
        session.flush()


@pytest.mark.parametrize("table", ["run", "activation", "task", "event", "data_record"])
def test_runtime_grants(session: Session, table: str) -> None:
    for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
        granted = (
            session.connection()
            .exec_driver_sql(
                "SELECT has_table_privilege('prozesswerk_app', %s, %s)",
                (table, privilege),
            )
            .scalar_one()
        )
        assert granted == (
            privilege == "INSERT"
            or (privilege == "SELECT" and table != "data_record")
            or (privilege == "UPDATE" and table in {"activation", "task"})
        )
        if table == "data_record":
            can_read = (
                session.connection()
                .exec_driver_sql(
                    "SELECT has_table_privilege('prozesswerk_data', 'data_record', %s)",
                    (privilege,),
                )
                .scalar_one()
            )
            assert can_read == (privilege == "SELECT")
    if table == "run":
        for column in (
            "definition_id",
            "starter_id",
            "status",
            "head_seq",
            "completed_at",
        ):
            granted = (
                session.connection()
                .exec_driver_sql(
                    "SELECT has_column_privilege('prozesswerk_app', 'run', %s, 'UPDATE')",
                    (column,),
                )
                .scalar_one()
            )
            assert granted == (column in {"status", "head_seq", "completed_at"})
