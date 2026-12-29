"""Manage engine sessions inside caller-owned PostgreSQL transactions."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID

import httpx2
import jwt
from authlib.common.errors import AuthlibBaseError  # type: ignore[import-untyped]
from cryptography.exceptions import InvalidTag
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, update
from sqlmodel import Session, col, select

from ..config.oidc import OIDCConfig
from ..config.session import SessionConfig
from ..db.audit import SystemEvent, SystemEventType
from ..db.identity import Identity, User
from ..db.sessions import (
    LoginSession,
    ProviderCredential,
    RevocationReceipt,
    SpentRefresh,
)
from .credentials import CredentialKeys, open_credential, seal_credential
from .fields import StoredText
from .groups import effective_groups, sync_groups
from .provider import FederatedLogin
from .tokens import Access, issue_access

logger = logging.getLogger(__name__)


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
    return _start(db, config, user_id, "local", at)


def _start(
    db: Session,
    config: SessionConfig,
    user_id: UUID,
    provider: str,
    at: datetime,
    credential: tuple[CredentialKeys, str] | None = None,
) -> Tokens:
    refresh = token_urlsafe(32)
    row = LoginSession(
        user_id=user_id,
        provider=provider,
        expires_at=at + config.session_ttl,
        refresh_hash=_digest(refresh),
    )
    pair = _issue(db, config, row, refresh, at)
    logger.info("User %s signed in with %s.", user_id, provider)
    if credential is not None:
        keys, token = credential
        db.add(seal_credential(keys, row, token))
        db.flush()
    return pair


class _Profile(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)
    iss: StoredText
    sub: StoredText = Field(min_length=1, max_length=255)
    name: StoredText | None = None
    email: StoredText | None = None


def issue_oidc(
    db: Session,
    config: SessionConfig,
    oidc: OIDCConfig,
    keys: CredentialKeys,
    claims: dict[str, object],
    provider_token: str,
    *,
    at: datetime,
) -> Tokens:
    """Provision a verified identity and store its grants and session atomically."""
    profile = _Profile.model_validate(claims)
    provider = f"oidc:{profile.iss}"
    # The first login has no identity row to lock. Serialise only this pair.
    lock_id = int.from_bytes(
        _digest(f"{provider}\0{profile.sub}")[:8], signed=True, byteorder="big"
    )
    db.exec(select(func.pg_advisory_xact_lock(lock_id)))
    identity = db.get(Identity, (provider, profile.sub))
    name = profile.name or profile.sub
    if identity is None:
        user = User(display_name=name, email=profile.email)
        db.add(user)
        db.flush()
        db.add(Identity(provider=provider, subject=profile.sub, user_id=user.id))
    else:
        user = db.exec(
            select(User)
            .where(User.id == identity.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).one()
        if not user.is_active:
            raise PermissionError("inactive_user")
        user.display_name = name
        user.email = profile.email
    sync_groups(db, user.id, claims, oidc, refresh=False)
    return _start(db, config, user.id, provider, at, (keys, provider_token))


def refresh_local(
    db: Session, config: SessionConfig, token: str, *, at: datetime, enabled: bool
) -> Tokens | None:
    """Rotate a local credential without enabling any external exchanges."""
    return refresh_session(
        db, config, token, clock=lambda: at, local_enabled=enabled, oidc=None
    )


def refresh_session(
    db: Session,
    config: SessionConfig,
    token: str,
    *,
    clock: Callable[[], datetime],
    local_enabled: bool,
    oidc: FederatedLogin | None,
) -> Tokens | None:
    """Rotate once. Commit even on refusal so reuse revokes the session."""
    at = clock()
    digest = _digest(token)
    # Match the user-before-session lock order of administrative revocation.
    if oidc is not None:
        db.exec(
            select(User.id)
            .join(LoginSession)
            .where(LoginSession.refresh_hash == digest)
            .with_for_update(of=User)
        ).one_or_none()
    # Under PostgreSQL READ COMMITTED, a concurrent rotation can change the
    # matching row while we wait. A second statement sees the newly spent hash.
    row = db.exec(
        select(LoginSession)
        .where(LoginSession.refresh_hash == digest)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one_or_none()
    if row is None:
        spent = db.get(SpentRefresh, digest)
        if spent is not None:
            _revoke(db, spent.session_id, at=at)
            logger.info(
                "Session %s revoked: the refresh token was already used.",
                spent.session_id,
            )
        return None
    if row.revoked_at is not None:
        logger.info("Session %s refused: it is already revoked.", row.id)
        return None
    if at >= row.expires_at:
        _erase_credential(db, row.id)
        logger.info("Session %s ended: it expired.", row.id)
        return None
    user = db.exec(
        select(User)
        .where(User.id == row.user_id)
        .execution_options(populate_existing=True)
    ).one()
    if not user.is_active:
        logger.info("Session %s refused: the user is inactive.", row.id)
        return None
    if row.provider == "local":
        if not local_enabled:
            logger.info("Session %s refused: local login is disabled.", row.id)
            return None
    else:
        if oidc is None or row.provider != f"oidc:{oidc.config.provider.issuer}":
            logger.info("Session %s refused: the provider is not configured.", row.id)
            return None
        try:
            _renew(db, row, user, oidc, clock)
        except (
            AuthlibBaseError,
            httpx2.HTTPError,
            jwt.PyJWTError,
            InvalidTag,
            KeyError,
            ValueError,
            TypeError,
        ) as exc:
            logger.info(
                "Session %s revoked: the provider refresh failed.",
                row.id,
                exc_info=exc,
            )
            _revoke(db, row.id, at=at)
            return None
    db.add(SpentRefresh(digest=digest, session_id=row.id))
    refresh = token_urlsafe(32)
    row.refresh_hash = _digest(refresh)
    return _issue(db, config, row, refresh, at)


def _renew(
    db: Session,
    row: LoginSession,
    user: User,
    oidc: FederatedLogin,
    clock: Callable[[], datetime],
) -> None:
    credential = db.get(ProviderCredential, row.id)
    if credential is None:
        raise ValueError("missing_provider_credential")
    subjects = db.exec(
        select(Identity.subject)
        .where(Identity.provider == row.provider, Identity.user_id == row.user_id)
        .limit(2)
    ).all()
    if len(subjects) != 1:
        raise ValueError("invalid_session_identity")
    subject = subjects[0]
    keys = oidc.config.keys
    token = open_credential(keys, row, credential)
    claims, replacement = oidc.provider.renew(token, subject, oidc.ids, clock=clock)
    profile = _Profile.model_validate(claims)
    sealed = seal_credential(keys, row, replacement)
    sync_groups(db, row.user_id, claims, oidc.config.groups, refresh=True)
    user.display_name = profile.name or profile.sub
    user.email = profile.email
    credential.ciphertext = sealed.ciphertext
    credential.key_id = sealed.key_id


def logout(db: Session, access: Access, *, at: datetime) -> None:
    """End only the signed-in session. Repeating logout preserves the first time."""
    _revoke(db, access.session_id, at=at, user_id=access.user_id)


def _revoke(
    db: Session, session_id: UUID, *, at: datetime, user_id: UUID | None = None
) -> None:
    statement = update(LoginSession).where(
        col(LoginSession.id) == session_id, col(LoginSession.revoked_at).is_(None)
    )
    if user_id is not None:
        statement = statement.where(col(LoginSession.user_id) == user_id)
    revoked = db.execute(
        statement.values(revoked_at=at).returning(col(LoginSession.id))
    ).scalar_one_or_none()
    if revoked is not None:
        _erase_credential(db, revoked)


def _erase_credential(db: Session, session_id: UUID) -> None:
    db.execute(
        delete(ProviderCredential).where(
            col(ProviderCredential.session_id) == session_id
        )
    )


class RequestConflict(Exception):
    """A request conflicts with stored state; ``problem`` names the cause."""

    def __init__(self, problem: str = "idempotency_conflict") -> None:
        super().__init__(problem)
        self.problem = problem


def revoke_user_sessions(
    db: Session,
    actor_id: UUID,
    user_id: UUID,
    reason: str,
    *,
    at: datetime,
    key: str,
    retention: timedelta,
) -> int:
    """Revoke and audit every open session in the caller’s transaction.

    Raises:
        PermissionError: The actor is not an administrator.
        ValueError: The reason is blank.
        LookupError: The target user does not exist.
        RequestConflict: This key was used with different parameters.
    """
    # Serialise receipt creation even when this key has never been used.
    db.exec(select(User.id).where(User.id == actor_id).with_for_update()).one_or_none()
    if "Administrators" not in effective_groups(db, actor_id):
        raise PermissionError("administrator_required")
    if not reason.strip():
        raise ValueError("reason_required")
    fingerprint = sha256(user_id.bytes + reason.encode()).digest()
    receipt = db.get(RevocationReceipt, (actor_id, key), populate_existing=True)
    if receipt is not None and receipt.expires_at > at:
        if receipt.request_hash != fingerprint:
            raise RequestConflict
        return receipt.revoked
    if db.get(User, user_id) is None:
        raise LookupError("user_not_found")
    count = end_open_sessions(db, actor_id, user_id, reason, at=at)
    db.merge(
        RevocationReceipt(
            actor_id=actor_id,
            key=key,
            request_hash=fingerprint,
            revoked=count,
            expires_at=at + retention,
        )
    )
    db.flush()
    return count


def end_open_sessions(
    db: Session,
    actor_id: UUID,
    user_id: UUID,
    reason: str,
    *,
    at: datetime,
    keep: UUID | None = None,
) -> int:
    """End a user’s open sessions except `keep`, audit each one, and count them."""
    statement = select(LoginSession).where(
        LoginSession.user_id == user_id,
        col(LoginSession.revoked_at).is_(None),
        LoginSession.expires_at > at,
    )
    if keep is not None:
        statement = statement.where(col(LoginSession.id) != keep)
    rows = db.exec(statement.order_by(col(LoginSession.id)).with_for_update()).all()
    for row in rows:
        _revoke(db, row.id, at=at)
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
    return len(rows)
