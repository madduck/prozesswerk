"""Append-only audit records for privileged actions outside a run."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlmodel import Field, SQLModel


class SystemEventType(StrEnum):
    """Event codes enforced by the database."""

    AdminBootstrapped = "AdminBootstrapped"
    SessionRevoked = "SessionRevoked"


class SystemEvent(SQLModel, table=True):
    """Record the principal, time and versioned details of a privileged action."""

    __tablename__ = "system_event"
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    type: SystemEventType = Field(
        sa_type=sa.Enum(
            SystemEventType,
            native_enum=False,
            create_constraint=True,
            name="system_event_type",
        )
    )
    actor: str
    occurred_at: datetime = Field(sa_type=sa.DateTime(timezone=True))
    payload: dict[str, object] = Field(sa_type=sa.JSON)
    schema_version: int = 1
