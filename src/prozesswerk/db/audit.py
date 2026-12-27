"""Append-only audit records for privileged actions outside a run."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlmodel import Field, Session, SQLModel, col, select


class SystemEventType(StrEnum):
    """Event codes enforced by the database."""

    AdminBootstrapped = "AdminBootstrapped"
    SessionRevoked = "SessionRevoked"
    DefinitionDeployed = "DefinitionDeployed"
    GroupCreated = "GroupCreated"
    GroupDeleted = "GroupDeleted"
    LocalUserCreated = "LocalUserCreated"
    MembershipAdded = "MembershipAdded"
    MembershipRemoved = "MembershipRemoved"
    UserDeactivated = "UserDeactivated"
    UserReactivated = "UserReactivated"
    DisplayNameChanged = "DisplayNameChanged"
    PasswordChanged = "PasswordChanged"
    WebhookCreated = "WebhookCreated"
    WebhookChanged = "WebhookChanged"
    WebhookDeleted = "WebhookDeleted"
    ProcessArchived = "ProcessArchived"
    ProcessRestored = "ProcessRestored"


class SystemEvent(SQLModel, table=True):
    """Record the principal, time and versioned details of a privileged action."""

    __tablename__ = "system_event"
    __table_args__ = (sa.Index("ix_system_event_page", "occurred_at", "id"),)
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


def system_events(
    db: Session, limit: int, cursor: UUID | None
) -> tuple[list[SystemEvent], UUID | None]:
    """Return a page after the given immutable event, newest first.

    Raises:
        ValueError: The cursor does not identify a system event.
    """
    query = select(SystemEvent)
    if cursor is not None:
        previous = db.get(SystemEvent, cursor)
        if previous is None:
            raise ValueError("invalid_cursor")
        query = query.where(
            sa.tuple_(col(SystemEvent.occurred_at), col(SystemEvent.id))
            < (previous.occurred_at, previous.id)
        )
    query = query.order_by(
        col(SystemEvent.occurred_at).desc(), col(SystemEvent.id).desc()
    ).limit(limit + 1)
    rows = list(db.exec(query))
    return rows[:limit], rows[limit - 1].id if len(rows) > limit else None
