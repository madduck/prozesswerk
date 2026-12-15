"""Server session state and spent refresh token digests."""

from datetime import datetime
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlmodel import Field, SQLModel


class LoginSession(SQLModel, table=True):
    """One login with a fixed expiry and one current engine credential."""

    __tablename__ = "session"
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="user.id", index=True)
    provider: str
    refresh_hash: bytes = Field(unique=True, repr=False, exclude=True)
    expires_at: datetime = Field(sa_type=sa.DateTime(timezone=True))
    revoked_at: datetime | None = Field(
        default=None, sa_type=sa.DateTime(timezone=True)
    )


class ProviderCredential(SQLModel, table=True):
    """An encrypted provider refresh token held separately from engine digests."""

    __tablename__ = "provider_credential"
    session_id: UUID = Field(
        primary_key=True, foreign_key="session.id", ondelete="CASCADE"
    )
    key_id: str
    ciphertext: bytes = Field(repr=False, exclude=True)


class RevocationReceipt(SQLModel, table=True):
    """Retain the original count, not the reason or any token, for request replay."""

    __tablename__ = "revocation_receipt"
    actor_id: UUID = Field(primary_key=True, foreign_key="user.id")
    key: str = Field(primary_key=True)
    request_hash: bytes
    revoked: int
    expires_at: datetime = Field(sa_type=sa.DateTime(timezone=True), index=True)


class SpentRefresh(SQLModel, table=True):
    """Link every rotated digest to the session it can revoke."""

    __tablename__ = "spent_refresh"
    digest: bytes = Field(primary_key=True, repr=False, exclude=True)
    session_id: UUID = Field(foreign_key="session.id", ondelete="CASCADE", index=True)
