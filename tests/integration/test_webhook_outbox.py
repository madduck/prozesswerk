"""Run events write outbox rows in their own transaction (ADR-0093, ADR-0049)."""

from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import UUID, uuid4
from zipfile import ZipFile

import pytest
from sqlalchemy import Engine, text
from sqlmodel import Session, select

from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.auth.tokens import Access
from prozesswerk.db.identity import Group, GroupMembership, Source
from prozesswerk.db.notifications import Notification, WebhookBinding
from prozesswerk.notifications.bindings import seal
from prozesswerk.processes.deployment import deploy
from prozesswerk.processes.execution import cancel, start

from .test_api import CREDS, NOW
from .test_provider_credentials import KEYS as _KEYS
from .test_webhook_bindings import _DRAFT

_AT = datetime(2026, 12, 22, 12, tzinfo=UTC)


def _deploy(engine: Engine) -> tuple[Access, UUID]:
    """Deploy the draft, which declares `finance` for `RunStarted` only."""
    data = BytesIO()
    with ZipFile(data, "w") as bundle:
        bundle.writestr("process.bpmn", _DRAFT)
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


def _bind(engine: Engine, url: str = "https://example.org/hooks/finance") -> None:
    key_id, sealed = seal(_KEYS, "Draft", "finance", "whsec_test")
    with Session(engine) as db, db.begin():
        db.add(
            WebhookBinding(
                process_name="Draft",
                webhook_name="finance",
                url=url,
                secret_ciphertext=sealed,
                key_id=key_id,
                updated_at=_AT,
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


def test_bound_webhook_queues_delivery_in_the_event_transaction(
    app_database: Engine,
) -> None:
    access, definition_id = _deploy(app_database)
    _bind(app_database)
    with Session(app_database) as db, db.begin():
        start(db, definition_id, access, _AT)
    with Session(app_database) as db:
        (row,) = db.exec(select(Notification)).all()
    assert (row.reason, row.status, row.event_seq) == (None, "pending", 1)
    assert _queued(app_database) == [str(row.id).encode()]


def test_rolled_back_event_leaves_no_outbox_row_or_job(app_database: Engine) -> None:
    access, definition_id = _deploy(app_database)
    _bind(app_database)
    with pytest.raises(RuntimeError), Session(app_database) as db, db.begin():
        start(db, definition_id, access, _AT)
        raise RuntimeError
    with Session(app_database) as db:
        assert db.exec(select(Notification)).all() == []
    assert _queued(app_database) == []
    with Session(app_database) as db:
        assert db.exec(text("SELECT count(*) FROM pgqueuer")).scalar_one() == 0
