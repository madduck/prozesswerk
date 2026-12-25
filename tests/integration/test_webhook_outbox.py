"""Run events write outbox rows in their own transaction (ADR-0093, ADR-0049)."""

from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import UUID, uuid4
from zipfile import ZipFile

import pytest
from sqlalchemy import Engine, text
from sqlmodel import Session, col, select

from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.auth.tokens import Access
from prozesswerk.db.identity import Group, GroupMembership, Source
from prozesswerk.db.notifications import Notification, Webhook, WebhookValue
from prozesswerk.db.runs import Event, Task
from prozesswerk.notifications.registry import seal
from prozesswerk.processes.deployment import deploy
from prozesswerk.processes.execution import cancel, start, submit

from .test_api import CREDS, NOW
from .test_provider_credentials import KEYS as _KEYS
from .test_webhook_registry import _DRAFT

_AT = datetime(2026, 12, 22, 12, tzinfo=UTC)


def _deploy(engine: Engine, xml: bytes = _DRAFT) -> tuple[Access, UUID]:
    """Deploy a definition. The draft declares `finance` for `RunStarted` only."""
    data = BytesIO()
    with ZipFile(data, "w") as bundle:
        bundle.writestr("process.bpmn", xml)
    with Session(engine) as db, db.begin():
        admin = bootstrap(db, "jane", CREDS["password"], at=NOW)
        designers = Group(name="Designers")
        db.add(designers)
        db.flush()
        db.add(
            GroupMembership(group_id=designers.id, user_id=admin, source=Source.local)
        )
        view = deploy(db, admin, data.getvalue(), uuid4(), NOW, timedelta(hours=1))
        return Access(user_id=admin, session_id=uuid4(), expires_at=_AT), view.id


def _register(
    engine: Engine,
    url: str = "https://example.org/hooks/finance",
    process: str | None = None,
) -> None:
    """Create the `finance` webhook with a known signing secret."""
    key_id, sealed = seal(_KEYS, "finance", "signing", "", "whsec_test")
    with Session(engine) as db, db.begin():
        db.add(
            Webhook(
                name="finance",
                description="",
                url=url,
                process_name=process,
                updated_at=_AT,
            )
        )
        db.flush()
        db.add(
            WebhookValue(
                webhook_name="finance", kind="signing", key_id=key_id, ciphertext=sealed
            )
        )


def _queued(engine: Engine) -> list[bytes]:
    with engine.connect() as conn:
        return list(
            conn.exec_driver_sql(
                "SELECT payload FROM pgqueuer WHERE entrypoint = 'webhook_delivery'"
            ).scalars()
        )


@pytest.mark.story("US-NTF-05")
def test_unbound_webhook_records_unbound_for_each_matching_event(
    app_database: Engine,
) -> None:
    access, definition_id = _deploy(app_database)
    with Session(app_database) as db, db.begin():
        run = start(db, definition_id, access, _AT)
        run_id = run.id
    with Session(app_database) as db, db.begin():
        cancel(db, run_id, access, "Mistaken start", _AT)
    with Session(app_database) as db:
        rows = db.exec(select(Notification)).all()
    assert [
        (row.process_name, row.webhook_name, row.event_seq, row.reason, row.status)
        for row in rows
    ] == [("Draft", "finance", 1, "unbound", "failed")]
    assert rows[0].attempts == 0 and rows[0].sent_at is None
    assert _queued(app_database) == []


@pytest.mark.story("US-DES-07")
def test_step_filter_selects_the_events_of_the_named_steps(
    app_database: Engine,
) -> None:
    """The second step runs too, but `finance` selected only its completion."""
    xml = _DRAFT.replace(
        b'events="RunStarted"',
        b'events="StepActivated::write StepCompleted::write StepCompleted::check"',
    ).replace(
        b'<sequenceFlow id="b" sourceRef="write" targetRef="end"/>',
        b"""<sequenceFlow id="b" sourceRef="write" targetRef="check"/>
    <userTask id="check"><extensionElements>
      <pw:actor source="participant" ref="author"/>
    </extensionElements></userTask>
    <sequenceFlow id="c" sourceRef="check" targetRef="end"/>""",
    )
    access, definition_id = _deploy(app_database, xml)
    with Session(app_database) as db, db.begin():
        run = start(db, definition_id, access, _AT)
        for _ in range(2):
            task = db.exec(select(Task).where(Task.status == "waiting")).one()
            submit(db, task.id, access, run.head_seq, {}, _AT)
    with Session(app_database) as db:
        sent = db.exec(
            select(Event)
            .join(
                Notification,
                (col(Notification.run_id) == col(Event.run_id))
                & (col(Notification.event_seq) == col(Event.seq)),
            )
            .order_by(col(Event.seq))
        ).all()
        steps = [(event.type, event.payload["step"]) for event in sent]
    assert steps == [
        ("StepActivated", "write"),
        ("StepCompleted", "write"),
        ("StepCompleted", "check"),
    ]


@pytest.mark.parametrize(("process", "used"), [("Draft", True), ("Other", False)])
def test_restricted_webhook_serves_its_own_definition_only(
    app_database: Engine, process: str, used: bool
) -> None:
    access, definition_id = _deploy(app_database)
    _register(app_database, process=process)
    with Session(app_database) as db, db.begin():
        start(db, definition_id, access, _AT)
    with Session(app_database) as db:
        (row,) = db.exec(select(Notification)).all()
    assert (row.reason, row.status) == (
        (None, "pending") if used else ("unbound", "failed")
    )
    assert len(_queued(app_database)) == used


def test_bound_webhook_queues_delivery_in_the_event_transaction(
    app_database: Engine,
) -> None:
    access, definition_id = _deploy(app_database)
    _register(app_database)
    with Session(app_database) as db, db.begin():
        start(db, definition_id, access, _AT)
    with Session(app_database) as db:
        (row,) = db.exec(select(Notification)).all()
    assert (row.reason, row.status, row.event_seq) == (None, "pending", 1)
    assert _queued(app_database) == [str(row.id).encode()]


def test_rolled_back_event_leaves_no_outbox_row_or_job(app_database: Engine) -> None:
    access, definition_id = _deploy(app_database)
    _register(app_database)
    with pytest.raises(RuntimeError), Session(app_database) as db, db.begin():
        start(db, definition_id, access, _AT)
        raise RuntimeError
    with Session(app_database) as db:
        assert db.exec(select(Notification)).all() == []
    assert _queued(app_database) == []
    with Session(app_database) as db:
        assert db.exec(text("SELECT count(*) FROM pgqueuer")).scalar_one() == 0
