"""Deployment webhook bindings and the notification outbox (ADR-0049, ADR-0023)."""

from datetime import datetime
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlmodel import Field, SQLModel


class WebhookBinding(SQLModel, table=True):
    """A deployment's endpoint for one declared webhook, applying to every version."""

    __tablename__ = "webhook_binding"
    process_name: str = Field(sa_type=sa.Text, primary_key=True)
    webhook_name: str = Field(sa_type=sa.Text, primary_key=True)
    url: str = Field(sa_type=sa.Text)
    secret_ciphertext: bytes
    key_id: str = Field(sa_type=sa.Text)
    updated_at: datetime = Field(sa_type=sa.DateTime(timezone=True))


class Notification(SQLModel, table=True):
    """One outbox row per receiver and run event, with no message body (ADR-0023)."""

    __tablename__ = "notification"
    __table_args__ = (
        sa.ForeignKeyConstraint(["run_id", "event_seq"], ["event.run_id", "event.seq"]),
        sa.UniqueConstraint("process_name", "webhook_name", "run_id", "event_seq"),
        sa.CheckConstraint("channel = 'webhook'", name="notification_channel"),
        sa.CheckConstraint(
            "status IN ('pending', 'sent', 'failed')", name="notification_status"
        ),
        sa.CheckConstraint(
            "reason IS NULL OR reason = 'unbound'", name="notification_reason"
        ),
        sa.CheckConstraint(
            "reason IS NULL OR status = 'failed'", name="notification_unbound_status"
        ),
        sa.CheckConstraint(
            "(status = 'sent') = (sent_at IS NOT NULL)", name="notification_sent"
        ),
        sa.CheckConstraint("attempts >= 0", name="notification_attempts"),
    )
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    channel: str = Field(sa_type=sa.Text)
    run_id: UUID
    event_seq: int
    process_name: str = Field(sa_type=sa.Text)
    webhook_name: str = Field(sa_type=sa.Text)
    reason: str | None = Field(default=None, sa_type=sa.Text)
    status: str = Field(sa_type=sa.Text)
    attempts: int = Field(default=0)
    last_error_class: str | None = Field(default=None, sa_type=sa.Text)
    created_at: datetime = Field(sa_type=sa.DateTime(timezone=True))
    sent_at: datetime | None = Field(default=None, sa_type=sa.DateTime(timezone=True))
