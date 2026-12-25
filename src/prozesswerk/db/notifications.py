"""Deployment webhooks and the notification outbox (ADR-0112, ADR-0023)."""

from datetime import datetime
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlmodel import Field, Session, SQLModel


class Webhook(SQLModel, table=True):
    """An endpoint of this deployment that definitions name (ADR-0112)."""

    __tablename__ = "webhook"
    __table_args__ = (
        sa.CheckConstraint("name ~ '^[a-z][a-z0-9-]{0,62}$'", name="webhook_name"),
    )
    name: str = Field(sa_type=sa.Text, primary_key=True)
    description: str = Field(sa_type=sa.Text)
    url: str = Field(sa_type=sa.Text)
    # The only definition that may use the webhook, or None for all of them.
    process_name: str | None = Field(default=None, sa_type=sa.Text)
    updated_at: datetime = Field(sa_type=sa.DateTime(timezone=True))


class WebhookValue(SQLModel, table=True):
    """A signing secret, bearer token, header or query parameter of a webhook.

    A secret value is stored sealed, with the ID of its key. Any other value is
    stored as text.
    """

    __tablename__ = "webhook_value"
    __table_args__ = (
        sa.CheckConstraint(
            "kind IN ('signing', 'bearer', 'header', 'query')",
            name="webhook_value_kind",
        ),
        sa.CheckConstraint(
            "(value IS NULL) = (ciphertext IS NOT NULL) "
            "AND (ciphertext IS NULL) = (key_id IS NULL)",
            name="webhook_value_sealed",
        ),
        sa.CheckConstraint(
            "kind IN ('header', 'query') OR (name = '' AND ciphertext IS NOT NULL)",
            name="webhook_value_secret_kinds",
        ),
    )
    webhook_name: str = Field(
        sa_column=sa.Column(
            sa.Text, sa.ForeignKey("webhook.name", ondelete="CASCADE"), primary_key=True
        )
    )
    kind: str = Field(sa_type=sa.Text, primary_key=True)
    name: str = Field(default="", sa_type=sa.Text, primary_key=True)
    value: str | None = Field(default=None, sa_type=sa.Text)
    ciphertext: bytes | None = None
    key_id: str | None = Field(default=None, sa_type=sa.Text)


def usable_webhook(db: Session, process: str, name: str) -> Webhook | None:
    """Return the webhook a definition names, unless it is for another definition."""
    webhook = db.get(Webhook, name)
    if webhook is None or webhook.process_name not in (None, process):
        return None
    return webhook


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
