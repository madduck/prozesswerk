"""Run golden scenarios against the migrated PostgreSQL database."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, time, timedelta
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZipFile

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection
from sqlmodel import Session, col, select

from prozesswerk.auth.tokens import Access
from prozesswerk.db.identity import Group, GroupMembership, Identity, Source, User
from prozesswerk.db.runs import Activation, DataRecord, Event, Run, Task
from prozesswerk.processes import deployment, escalation, execution

_DAY = datetime(2026, 1, 1, tzinfo=UTC)
_USERS = {
    name: UUID(int=i)
    for i, name in enumerate(("jane", "mary", "ben", "joe", "alice", "emily"), 1)
}
_NAMES = {user_id: name for name, user_id in _USERS.items()}


def _access(by: str) -> Access:
    return Access(_USERS[by], uuid4(), _DAY + timedelta(days=1))


def _at(value: str) -> datetime:
    """Read a time on the first day, or some days later, such as `+5 09:00`."""
    days, _, clock = value.rpartition(" ")
    day = _DAY + timedelta(days=int(days or 0))
    return datetime.combine(day, time.fromisoformat(clock), UTC)


@contextmanager
def _session(connection: Connection) -> Iterator[Session]:
    with (
        Session(connection, join_transaction_mode="create_savepoint") as db,
        db.begin(),
    ):
        yield db


@pytest.fixture
def process(connection: Connection) -> "_Process":
    """Apply the production migrations inside the test’s rollback boundary."""
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "head")
    return _Process(connection)


class _Process:
    def __init__(self, connection: Connection) -> None:
        self.connection = connection

    def deploy(self, example: str, *, groups: dict[str, list[str]]) -> "_Run":
        """Bind local actors and deploy the example bundle."""
        root = Path("examples") / example / "bundle"
        raw = BytesIO()
        with ZipFile(raw, "w") as archive:
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(root))

        with _session(self.connection) as db:
            db.add_all(User(id=uid, display_name=name) for name, uid in _USERS.items())
            db.flush()
            for name, uid in _USERS.items():
                db.add(Identity(provider="local", subject=name, user_id=uid))
            for name, members in (groups | {"Designers": ["jane"]}).items():
                group = Group(name=name)
                db.add(group)
                db.flush()
                for member in members:
                    db.add(
                        GroupMembership(
                            group_id=group.id,
                            user_id=_USERS[member],
                            source=Source.local,
                        )
                    )
            db.flush()
            definition = deployment.deploy(
                db, _USERS["jane"], raw.getvalue(), uuid4(), _DAY, timedelta(hours=1)
            )
            return _Run(self.connection, definition.id)


class _Run:
    def __init__(self, connection: Connection, definition_id: UUID) -> None:
        self.connection = connection
        self.definition_id = definition_id
        self.id: UUID

    def start(self, *, by: str, at: str, **kickoff: object) -> None:
        """Start the deployed definition at the scenario time, with any start values."""
        with _session(self.connection) as db:
            self.id = execution.start(
                db, self.definition_id, _access(by), _at(at), kickoff
            ).id

    def send_back(self, to: str, *, by: str, at: str, reason: str) -> None:
        """Send the run back to a finished step."""
        with _session(self.connection) as db:
            head = db.exec(select(Run.head_seq).where(Run.id == self.id)).one()
            execution.revert(db, self.id, _access(by), to, reason, head, _at(at))

    def close(self, step: str, *, by: str, at: str) -> None:
        """Close an open vote by hand."""
        with _session(self.connection) as db:
            head = db.exec(select(Run.head_seq).where(Run.id == self.id)).one()
            vote = db.exec(
                select(Activation.id).where(
                    Activation.run_id == self.id,
                    Activation.step_id == step,
                    Activation.status == "open",
                )
            ).one()
            execution.close(db, vote, _access(by), head, _at(at))

    def wait(self, *, at: str) -> int:
        """Let time pass, and return how many steps escalated."""
        with _session(self.connection) as db:
            due = escalation.overdue(db, _at(at))
            return sum(execution.escalate(db, step, _at(at)) for step in due)

    def undo(self, *, by: str, at: str, reason: str | None = None) -> None:
        """Undo the latest time the run was sent back."""
        with _session(self.connection) as db:
            head = db.exec(select(Run.head_seq).where(Run.id == self.id)).one()
            execution.undo_revert(db, self.id, _access(by), reason, head, _at(at))

    def task(self, step: str) -> "_Task":
        """Select a step for the next submission."""
        return _Task(self, step)

    @property
    def status(self) -> str:
        """Read the persisted run status."""
        with _session(self.connection) as db:
            return db.exec(select(Run.status).where(Run.id == self.id)).one()

    def trace(self) -> list[dict[str, object]]:
        """Render the event log in sequence order with scenario actor names."""
        with _session(self.connection) as db:
            events = db.exec(
                select(Event).where(Event.run_id == self.id).order_by(col(Event.seq))
            )
            return [_event(event) for event in events]

    def state(self) -> dict[str, list[dict[str, object]]]:
        """Order each activation by its first task, including parallel steps."""
        activations: dict[UUID, dict[str, object]] = {}
        tasks: list[dict[str, object]] = []
        with _session(self.connection) as db:
            rows = db.exec(
                select(Activation, Task)
                .join(Task)
                .where(Activation.run_id == self.id)
                .order_by(col(Task.created_seq))
            )
            for activation, task in rows:
                activations.setdefault(
                    activation.id,
                    {
                        "step": activation.step_id,
                        "close_reason": activation.close_reason,
                        "outcome": activation.outcome,
                    },
                )
                item = {
                    "step": activation.step_id,
                    "actor": _NAMES[task.actor_id],
                    "status": task.status,
                }
                if task.choice is not None:
                    item["choice"] = task.choice
                tasks.append(item)
        return {"activations": list(activations.values()), "tasks": tasks}


class _Task:
    def __init__(self, run: _Run, step: str) -> None:
        self.run = run
        self.step = step

    def act(
        self,
        *,
        by: str,
        at: str,
        choice: str,
        reason: str | None = None,
        **data: object,
    ) -> None:
        """Submit the actor’s waiting task and check the stored form values."""
        access = _access(by)
        with _session(self.run.connection) as db:
            task = db.exec(
                select(Task)
                .join(Activation)
                .where(
                    Activation.run_id == self.run.id,
                    Activation.step_id == self.step,
                    Task.actor_id == access.user_id,
                    Task.status == "waiting",
                )
            ).one()
            head = db.exec(select(Run.head_seq).where(Run.id == self.run.id)).one()
            execution.submit(
                db, task.id, access, head, data, _at(at), choice=choice, reason=reason
            )
            task_id = task.id

        with _session(self.run.connection) as db:
            submitted = db.get(Task, task_id)
            assert submitted is not None
            assert submitted.choice == choice
            event = db.get(Event, (self.run.id, submitted.submitted_seq))
            assert event is not None
            ref = event.payload["data_ref"]
            if data:
                assert submitted.data_ref is not None
                assert ref == str(submitted.data_ref)
                record = db.get(DataRecord, submitted.data_ref)
                assert record is not None
                assert record.body == data
            else:
                assert ref is None and submitted.data_ref is None


def _event(event: Event) -> dict[str, object]:
    payload = event.payload
    at = event.recorded_at.astimezone(UTC)
    days = (at - _DAY).days
    item: dict[str, object] = {
        "at": (f"+{days} " if days else "") + at.strftime("%H:%M"),
        "type": event.type,
    }
    if event.type not in {
        "RunStarted",
        "RunCompleted",
        "RunReverted",
        "RevertUndone",
    }:
        item["step"] = payload["step"]
    if event.type != "RunRenamed" and event.actor_id is not None:
        item["actor"] = _NAMES[event.actor_id]
    match event.type:
        case "StepActivated":
            actors = payload["actors"]
            assert isinstance(actors, list)
            item["actors"] = [_NAMES[UUID(actor)] for actor in actors]
        case "TaskCreated":
            item["actor"] = _NAMES[UUID(str(payload["actor"]))]
        case "TaskSubmitted":
            item["choice"] = payload["choice"]
            item["has_data"] = payload["data_ref"] is not None
        case "RunReverted":
            item["target"] = payload["target"]
            item["undone"] = payload["undone"]
            item["was_completed"] = payload["was_completed"]
            if isinstance(blocked := payload.get("blocked"), dict):
                item["blocked"] = blocked["step"]
        case "RunCompleted":
            if payload["ends"] != ["end"]:
                item["ends"] = payload["ends"]
        case "RevertUndone":
            item["discarded"] = payload["discarded"]
        case "EscalationFired":
            item["action"] = payload["action"]
        case "ActivationClosed":
            item["reason"] = payload["reason"]
            item["outcome"] = payload["outcome"]
    return item
