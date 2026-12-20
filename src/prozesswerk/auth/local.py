"""Local password checks and PostgreSQL-backed failure limits."""

from datetime import datetime
from enum import Enum
from hashlib import sha256
from ipaddress import IPv4Address, IPv6Address
from secrets import token_urlsafe
from uuid import UUID

from argon2 import PasswordHasher, Type
from argon2.exceptions import VerifyMismatchError
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, select

from ..config.auth import LoginLimits
from ..config.session import SessionConfig
from ..db.identity import Identity, LocalCredential, User
from ..db.login import LoginFailures
from .sessions import Tokens, issue_local


class Refusal(Enum):
    """Public login outcomes that do not disclose the existence of an account."""

    invalid = "invalid_credentials"
    limited = "login_limited"


class LocalLogin:
    """Verify passwords with the same Argon2id work for unknown usernames."""

    def __init__(self, limits: LoginLimits, sessions: SessionConfig) -> None:
        self.limits = limits
        self.sessions = sessions
        self.hasher = PasswordHasher(type=Type.ID)
        self.dummy = self.hasher.hash(token_urlsafe(32))

    def authenticate(
        self,
        db: Session,
        username: str,
        password: str,
        address: IPv4Address | IPv6Address,
        *,
        at: datetime,
    ) -> Tokens | Refusal:
        """Check credentials and issue a session. Refusals need committing."""
        result = self.verify(db, username, password, address, at=at)
        if isinstance(result, Refusal):
            return result
        return issue_local(db, self.sessions, result, at=at)

    def verify(
        self,
        db: Session,
        username: str,
        password: str,
        address: IPv4Address | IPv6Address,
        *,
        at: datetime,
    ) -> UUID | Refusal:
        """Return the active account’s ID for valid credentials, without a session.

        The caller must commit refusals to retain failures.
        """
        counters = []
        # Lock IP first so a blocked client cannot allocate rows for new usernames.
        for name, limit in (
            (f"ip:{address}", self.limits.per_ip),
            (f"user:{username}", self.limits.per_username),
        ):
            key = sha256(name.encode()).digest()
            db.execute(
                insert(LoginFailures)
                .values(key=key, failures=0, expires_at=at + self.limits.window)
                .on_conflict_do_nothing()
            )
            counter = db.exec(
                select(LoginFailures)
                .where(LoginFailures.key == key)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).one()
            if counter.expires_at <= at:
                counter.failures = 0
                counter.expires_at = at + self.limits.window
            if counter.failures >= limit:
                return Refusal.limited
            counters.append(counter)
        record = db.exec(
            select(User.id, User.is_active, LocalCredential.password_hash)
            .join(Identity)
            .join_from(User, LocalCredential)
            .where(Identity.provider == "local", Identity.subject == username)
        ).one_or_none()
        user_id, active, digest = record or (None, False, self.dummy)
        try:
            self.hasher.verify(digest, password)
        except VerifyMismatchError:
            pass
        else:
            if active and user_id is not None:
                return user_id
        for counter in counters:
            counter.failures += 1
        return Refusal.invalid
