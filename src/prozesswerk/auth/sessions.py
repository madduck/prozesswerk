"""Manage engine sessions inside caller-owned PostgreSQL transactions."""

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID

from sqlalchemy import update
from sqlmodel import Session, col, select

from ..config.session import SessionConfig
from ..db.audit import SystemEvent, SystemEventType
from ..db.identity import User
from ..db.sessions import LoginSession, SpentRefresh
from .groups import effective_groups
from .tokens import Access, issue_access


@dataclass(frozen=True, repr=False)
class Tokens:
    """One response. Never persist the raw credentials."""

    access_token: str
    refresh_token: str


def _digest(token: str) -> bytes:
    return sha256(token.encode()).digest()


def _issue(
    db: Session, config: SessionConfig, row: LoginSession, refresh: str, at: datetime
) -> Tokens:
    db.add(row)
    db.flush()
    return Tokens(issue_access(config, row.user_id, row.id, at=at), refresh)


def issue_local(
    db: Session, config: SessionConfig, user_id: UUID, *, at: datetime
) -> Tokens:
    """Start a session after successful local authentication."""
    refresh = token_urlsafe(32)
    row = LoginSession(
        user_id=user_id,
        provider="local",
        expires_at=at + config.session_ttl,
        refresh_hash=_digest(refresh),
    )
    return _issue(db, config, row, refresh, at)


def refresh_local(
    db: Session, config: SessionConfig, token: str, *, at: datetime, enabled: bool
) -> Tokens | None:
    """Rotate once. Commit even on refusal so reuse revokes the session."""
    digest = _digest(token)
    # Under PostgreSQL READ COMMITTED, a concurrent rotation can change the
    # matching row while we wait. A second statement sees the newly spent hash.
    row = db.exec(
        select(LoginSession)
        .where(LoginSession.refresh_hash == digest, LoginSession.provider == "local")
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one_or_none()
    if row is None:
        spent = db.get(SpentRefresh, digest)
        if spent is not None:
            db.execute(
                update(LoginSession)
                .where(
                    col(LoginSession.id) == spent.session_id,
                    col(LoginSession.revoked_at).is_(None),
                )
                .values(revoked_at=at)
            )
        return None
    if not enabled or row.revoked_at is not None or at >= row.expires_at:
        return None
    if not db.exec(select(User.is_active).where(User.id == row.user_id)).one():
        return None
    db.add(SpentRefresh(digest=digest, session_id=row.id))
    refresh = token_urlsafe(32)
    row.refresh_hash = _digest(refresh)
    return _issue(db, config, row, refresh, at)


def logout(db: Session, access: Access, *, at: datetime) -> None:
    """End only the signed-in session. Repeating logout preserves the first time."""
    db.execute(
        update(LoginSession)
        .where(
            col(LoginSession.id) == access.session_id,
            col(LoginSession.user_id) == access.user_id,
            col(LoginSession.revoked_at).is_(None),
        )
        .values(revoked_at=at)
    )


def revoke_user_sessions(
    db: Session, actor_id: UUID, user_id: UUID, reason: str, *, at: datetime
) -> int:
    """Revoke and audit every open session in the caller’s transaction.

    Raises:
        PermissionError: The actor is not an administrator.
        ValueError: The reason is blank.
    """
    if "Administrators" not in effective_groups(db, actor_id):
        raise PermissionError("administrator_required")
    if not reason.strip():
        raise ValueError("reason_required")
    rows = db.exec(
        select(LoginSession)
        .where(
            LoginSession.user_id == user_id,
            col(LoginSession.revoked_at).is_(None),
            LoginSession.expires_at > at,
        )
        .order_by(col(LoginSession.id))
        .with_for_update()
    ).all()
    for row in rows:
        row.revoked_at = at
        db.add(
            SystemEvent(
                type=SystemEventType.SessionRevoked,
                actor=str(actor_id),
                occurred_at=at,
                payload={
                    "user_id": str(user_id),
                    "session_id": str(row.id),
                    "reason": reason,
                },
            )
        )
    db.flush()
    return len(rows)
