"""Exercise session rotation with real transactions and restricted grants."""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from threading import Barrier
from uuid import UUID

import pytest
from pydantic import SecretBytes
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.auth.sessions import (
    Tokens,
    issue_local,
    logout,
    refresh_local,
    revoke_user_sessions,
)
from prozesswerk.auth.tokens import Access, verify_access
from prozesswerk.config.session import SessionConfig
from prozesswerk.db.audit import SystemEvent, SystemEventType
from prozesswerk.db.identity import Group, GroupMembership, Source, User
from prozesswerk.db.sessions import LoginSession, SpentRefresh

NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)
CONFIG = SessionConfig(
    signing_key=SecretBytes(b"test-only-" * 4), session_ttl=timedelta(days=1)
)


def _issue(db: Session) -> tuple[UUID, Tokens, Access]:
    user = User(display_name="Jane")
    db.add(user)
    db.flush()
    tokens = issue_local(db, CONFIG, user.id, at=NOW)
    access = verify_access(CONFIG, tokens.access_token, at=NOW)
    assert access is not None
    return user.id, tokens, access


def test_t10_reuse_after_multiple_rotations(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    _, first, access = _issue(session)
    second = refresh_local(session, CONFIG, first.refresh_token, at=NOW, enabled=True)
    assert second is not None
    third = refresh_local(session, CONFIG, second.refresh_token, at=NOW, enabled=True)
    assert third is not None
    assert len({first.refresh_token, second.refresh_token, third.refresh_token}) == 3
    assert set(session.exec(select(SpentRefresh.digest))) == {
        sha256(t.refresh_token.encode()).digest() for t in (first, second)
    }
    row = session.get(LoginSession, access.session_id)
    assert row.refresh_hash == sha256(third.refresh_token.encode()).digest()
    assert first.refresh_token not in repr(first)
    with caplog.at_level(logging.INFO, logger="prozesswerk.auth.sessions"):
        assert (
            refresh_local(session, CONFIG, first.refresh_token, at=NOW, enabled=True)
            is None
        )
        assert (
            refresh_local(session, CONFIG, third.refresh_token, at=NOW, enabled=True)
            is None
        )
    assert "revoked: the refresh token was already used." in caplog.text
    assert "refused: it is already revoked." in caplog.text
    assert row.revoked_at == NOW


def test_refresh_checks_account_policy_and_absolute_expiry(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="prozesswerk.auth.sessions")
    uid, pair, access = _issue(session)
    assert refresh_local(session, CONFIG, "unknown", at=NOW, enabled=True) is None
    assert (
        refresh_local(session, CONFIG, pair.refresh_token, at=NOW, enabled=False)
        is None
    )
    assert "refused: local login is disabled." in caplog.text
    user = session.get(User, uid)
    user.is_active = False
    assert (
        refresh_local(session, CONFIG, pair.refresh_token, at=NOW, enabled=True) is None
    )
    assert "refused: the user is inactive." in caplog.text
    user.is_active = True
    deadline = NOW + CONFIG.session_ttl
    last = refresh_local(
        session,
        CONFIG,
        pair.refresh_token,
        at=deadline - timedelta(seconds=1),
        enabled=True,
    )
    assert last is not None
    assert (
        refresh_local(session, CONFIG, last.refresh_token, at=deadline, enabled=True)
        is None
    )
    assert "ended: it expired." in caplog.text
    assert session.get(LoginSession, access.session_id).expires_at == deadline


def test_logout_only_own_session(session: Session) -> None:
    uid, pair, access = _issue(session)
    _, _, another = _issue(session)
    logout(
        session, Access(another.user_id, access.session_id, access.expires_at), at=NOW
    )
    assert session.get(LoginSession, access.session_id).revoked_at is None
    logout(session, access, at=NOW)
    logout(session, access, at=NOW + timedelta(seconds=1))
    assert session.get(LoginSession, access.session_id).revoked_at == NOW
    assert (
        refresh_local(session, CONFIG, pair.refresh_token, at=NOW, enabled=True) is None
    )
    assert verify_access(CONFIG, pair.access_token, at=NOW).user_id == uid


@pytest.mark.story("US-AUTH-04")
def test_t09_admin_revocation_checks_database_and_audits(session: Session) -> None:
    uid, first, access = _issue(session)
    second = issue_local(session, CONFIG, uid, at=NOW)
    admin, unrelated, _ = _issue(session)
    with pytest.raises(PermissionError):
        revoke_user_sessions(
            session,
            admin,
            uid,
            "lost device",
            at=NOW,
            key="one",
            retention=timedelta(days=1),
        )
    group = session.exec(select(Group)).one()
    session.add(GroupMembership(user_id=admin, group_id=group.id, source=Source.local))
    with pytest.raises(ValueError):
        revoke_user_sessions(
            session, admin, uid, "  ", at=NOW, key="one", retention=timedelta(days=1)
        )
    assert (
        revoke_user_sessions(
            session,
            admin,
            uid,
            "lost device",
            at=NOW,
            key="one",
            retention=timedelta(days=1),
        )
        == 2
    )
    assert (
        revoke_user_sessions(
            session,
            admin,
            uid,
            "lost device",
            at=NOW,
            key="two",
            retention=timedelta(days=1),
        )
        == 0
    )
    for token in (first, second):
        assert (
            refresh_local(session, CONFIG, token.refresh_token, at=NOW, enabled=True)
            is None
        )
        assert (
            verify_access(CONFIG, token.access_token, at=NOW + timedelta(seconds=299))
            is not None
        )
        assert (
            verify_access(CONFIG, token.access_token, at=NOW + timedelta(seconds=300))
            is None
        )
    assert (
        refresh_local(session, CONFIG, unrelated.refresh_token, at=NOW, enabled=True)
        is not None
    )
    events = session.exec(select(SystemEvent)).all()
    assert len(events) == 2
    assert str(access.session_id) in {event.payload["session_id"] for event in events}
    for event in events:
        assert event.type == SystemEventType.SessionRevoked
        assert event.actor == str(admin)
        assert event.occurred_at == NOW
        assert event.payload["user_id"] == str(uid)
        assert event.payload["reason"] == "lost device"


def test_concurrent_revoke_replays_count_until_expiry(app_database: Engine) -> None:
    with Session(app_database) as db, db.begin():
        uid, _, _ = _issue(db)
        actor, _, _ = _issue(db)
        group = db.exec(select(Group)).one()
        db.add(GroupMembership(user_id=actor, group_id=group.id, source=Source.local))
    ready = Barrier(2, timeout=10)
    retention = timedelta(hours=1)

    def attempt(_: int) -> int:
        with Session(app_database) as db, db.begin():
            db.connection()
            ready.wait()
            return revoke_user_sessions(
                db, actor, uid, "lost", at=NOW, key="repeat", retention=retention
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(attempt, range(2))) == [1, 1]
    with Session(app_database) as db, db.begin():
        assert db.exec(select(SystemEvent)).one().payload["reason"] == "lost"
        assert (
            revoke_user_sessions(
                db,
                actor,
                uid,
                "new",
                at=NOW + retention,
                key="repeat",
                retention=retention,
            )
            == 0
        )


def test_concurrent_refresh_revokes_winners_token(app_database: Engine) -> None:
    with Session(app_database) as db, db.begin():
        _, first, _ = _issue(db)
    ready = Barrier(2, timeout=10)

    def attempt(_: int) -> Tokens | None:
        with Session(app_database) as db, db.begin():
            db.connection()
            ready.wait()
            return refresh_local(db, CONFIG, first.refresh_token, at=NOW, enabled=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))
    assert results.count(None) == 1
    (winner,) = [t for t in results if t is not None]
    with Session(app_database) as db, db.begin():
        assert (
            refresh_local(db, CONFIG, winner.refresh_token, at=NOW, enabled=True)
            is None
        )
        assert db.exec(select(LoginSession)).one().revoked_at == NOW
