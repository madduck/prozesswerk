"""Persistent failure counters shared across login workers."""

from datetime import datetime

import sqlalchemy as sa
from sqlmodel import Field, SQLModel


class DeviceGrant(SQLModel, table=True):
    """Encrypted provider device code and server-enforced polling limits."""

    __tablename__ = "device_grant"
    digest: bytes = Field(primary_key=True)
    ciphertext: bytes = Field(repr=False, exclude=True)
    key_id: str
    interval: int
    next_poll: datetime = Field(sa_type=sa.DateTime(timezone=True))
    expires_at: datetime = Field(sa_type=sa.DateTime(timezone=True), index=True)


class LoginAttempt(SQLModel, table=True):
    """One short-lived authorisation request bound to the initiating browser."""

    __tablename__ = "login_attempt"
    digest: bytes = Field(primary_key=True)
    nonce: str
    return_to: str
    redirect_uri: str
    # Where a failure leads, or null for a JSON problem (ADR-0122).
    failure_to: str | None = None
    expires_at: datetime = Field(sa_type=sa.DateTime(timezone=True), index=True)


class LoginFailures(SQLModel, table=True):
    """One fixed window per hashed username or client address."""

    __tablename__ = "login_failures"
    key: bytes = Field(primary_key=True)
    failures: int
    expires_at: datetime = Field(sa_type=sa.DateTime(timezone=True), index=True)
