"""Deactivating an account ends its sessions and refuses unsafe cases."""

from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZipFile

import pytest
from pydantic import SecretBytes
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.auth.administration import (
    add_local_membership,
    create_group,
    create_local_user,
    deactivate_user,
)
from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.auth.sessions import issue_local, refresh_local
from prozesswerk.auth.tokens import Access
from prozesswerk.config.session import SessionConfig
from prozesswerk.db.audit import SystemEvent, SystemEventType
from prozesswerk.db.identity import User
from prozesswerk.db.sessions import LoginSession
from prozesswerk.processes import deployment, execution

pytestmark = pytest.mark.story("US-AUTH-06")
WHEN = datetime(2026, 12, 20, 9, tzinfo=UTC)
PASSWORD = "disposable-test-passphrase"
SESSIONS = SessionConfig(
    signing_key=SecretBytes(b"test-only-" * 4), session_ttl=timedelta(days=1)
)


def _bundle() -> bytes:
    root = Path("examples/team-signoff/bundle")
    archive = BytesIO()
    with ZipFile(archive, "w") as bundle:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                bundle.writestr(path.relative_to(root).as_posix(), path.read_bytes())
    return archive.getvalue()


@pytest.fixture
def people(app_database: Engine) -> dict[str, UUID]:
    """An administrator, a designer who starts a run, and a bystander."""
    with Session(app_database) as db, db.begin():
        sam = bootstrap(db, "sam", PASSWORD, at=WHEN)
        for name in ("Designers", "Finance"):
            create_group(db, sam, name, at=WHEN)
        add_local_membership(db, sam, sam, "Designers", at=WHEN)
        ids = {"sam": sam}
        for name in ("jane", "joe", "alice", "emily", "finance"):
            ids[name] = create_local_user(db, sam, name, PASSWORD, at=WHEN).id
        return ids


def _start_run(app_database: Engine, ids: dict[str, UUID]) -> None:
    with Session(app_database) as db, db.begin():
        definition = deployment.deploy(
            db, ids["sam"], _bundle(), uuid4(), WHEN, timedelta(hours=1)
        )
        access = Access(ids["jane"], uuid4(), WHEN + timedelta(days=1))
        execution.start(db, definition.id, access, WHEN)


def test_deactivation_ends_sessions_and_blocks_refresh(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    with Session(app_database) as db, db.begin():
        token = issue_local(db, SESSIONS, people["joe"], at=WHEN).refresh_token
    with Session(app_database) as db, db.begin():
        assert deactivate_user(
            db, people["sam"], people["joe"], "left the team", at=WHEN
        )
    with Session(app_database) as db, db.begin():
        assert not deactivate_user(
            db, people["sam"], people["joe"], "left the team", at=WHEN
        )
        assert refresh_local(db, SESSIONS, token, at=WHEN, enabled=True) is None
        session = db.exec(
            select(LoginSession).where(LoginSession.user_id == people["joe"])
        ).one()
        assert session.revoked_at == WHEN
        events = db.exec(
            select(SystemEvent).where(
                SystemEvent.type == SystemEventType.UserDeactivated
            )
        ).all()
        assert [event.payload for event in events] == [
            {"user_id": str(people["joe"]), "reason": "left the team"}
        ]
        assert [event.actor for event in events] == [str(people["sam"])]


def test_waiting_work_blocks_deactivation(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    _start_run(app_database, people)
    with (
        Session(app_database) as db,
        db.begin(),
        pytest.raises(ValueError, match="user_has_waiting_tasks"),
    ):
        deactivate_user(db, people["sam"], people["jane"], "left", at=WHEN)
    with Session(app_database) as db:
        assert db.get_one(User, people["jane"]).is_active


def test_last_active_administrator_is_kept(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    with Session(app_database) as db, db.begin():
        with pytest.raises(ValueError, match="last_active_administrator"):
            deactivate_user(db, people["sam"], people["sam"], "left", at=WHEN)
        add_local_membership(
            db, people["sam"], people["joe"], "Administrators", at=WHEN
        )
        assert deactivate_user(db, people["sam"], people["sam"], "left", at=WHEN)


def test_only_administrators_with_a_reason_can_deactivate(
    app_database: Engine, people: dict[str, UUID]
) -> None:
    with Session(app_database) as db, db.begin():
        with pytest.raises(PermissionError, match="administrator_required"):
            deactivate_user(db, people["joe"], people["alice"], "left", at=WHEN)
        with pytest.raises(ValueError, match="reason_required"):
            deactivate_user(db, people["sam"], people["alice"], "  ", at=WHEN)
        with pytest.raises(LookupError, match="user_not_found"):
            deactivate_user(db, people["sam"], uuid4(), "left", at=WHEN)
