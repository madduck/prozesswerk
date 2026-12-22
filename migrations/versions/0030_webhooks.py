"""Declare, bind and deliver webhooks (ADR-0093, ADR-0049, ADR-0023, ADR-0020).

PgQueuer creates its own tables in the default schema. The owner role cannot
create a schema, so they stay there. Their names start with `pgqueuer`.
"""

import sqlalchemy as sa
from alembic import op
from pgqueuer import DBSettings
from pgqueuer.adapters.persistence.schema_ddl import render_install, render_uninstall

revision = "0030"
down_revision = "0029"

_QUEUE = DBSettings()
_QUEUE_TABLES = (
    "pgqueuer",
    "pgqueuer_log",
    "pgqueuer_schedules",
    "pgqueuer_statistics",
)
_EVENTS = (
    "RunStarted",
    "StepActivated",
    "TaskCreated",
    "TaskSubmitted",
    "ActivationClosed",
    "StepCompleted",
    "RunCompleted",
    "RunCancelled",
    "RunArchived",
)


def upgrade() -> None:
    """Create declarations, bindings, the outbox and the job queue tables."""
    op.create_table(
        "definition_declared_webhook",
        sa.Column(
            "definition_id", sa.Uuid, sa.ForeignKey("definition.id"), primary_key=True
        ),
        sa.Column("name", sa.Text, primary_key=True),
        sa.Column("event_types", sa.ARRAY(sa.Text), nullable=False),
        sa.CheckConstraint(
            "name ~ '^[a-z][a-z0-9-]{0,62}$'", name="definition_declared_webhook_name"
        ),
        sa.CheckConstraint(
            "cardinality(event_types) > 0 AND event_types <@ ARRAY["
            + ", ".join(f"'{name}'" for name in _EVENTS)
            + "]::text[]",
            name="definition_declared_webhook_events",
        ),
    )
    op.create_table(
        "webhook_binding",
        sa.Column("process_name", sa.Text, primary_key=True),
        sa.Column("webhook_name", sa.Text, primary_key=True),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("secret_ciphertext", sa.LargeBinary, nullable=False),
        sa.Column("key_id", sa.Text, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "notification",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("channel", sa.Text, nullable=False),
        sa.Column("run_id", sa.Uuid, nullable=False),
        sa.Column("event_seq", sa.Integer, nullable=False),
        sa.Column("process_name", sa.Text, nullable=False),
        sa.Column("webhook_name", sa.Text, nullable=False),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("last_error_class", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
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
    op.execute("GRANT SELECT, INSERT ON definition_declared_webhook TO prozesswerk_app")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON webhook_binding TO prozesswerk_app"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON notification TO prozesswerk_app")
    op.execute(render_install(_QUEUE))
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON "
        + ", ".join(_QUEUE_TABLES)
        + " TO prozesswerk_app"
    )
    op.execute(
        "GRANT USAGE ON pgqueuer_id_seq, pgqueuer_log_id_seq, "
        "pgqueuer_schedules_id_seq, pgqueuer_statistics_id_seq TO prozesswerk_app"
    )


def downgrade() -> None:
    """Refuse while notifications or bindings exist, then drop the webhook tables.

    Notification rows are the delivery record (ADR-0050), so the downgrade stops
    if any exist, as voting closures do in revision 0029. Bindings hold sealed
    signing secrets (ADR-0096), which cannot be rebuilt, so it stops for them too.
    """
    op.execute("LOCK TABLE notification, webhook_binding IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM notification) THEN
                RAISE EXCEPTION 'Cannot drop notification history';
            END IF;
        END $$
    """)
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM webhook_binding) THEN
                RAISE EXCEPTION 'Cannot drop webhook bindings';
            END IF;
        END $$
    """)
    op.drop_table("notification")
    op.drop_table("webhook_binding")
    op.drop_table("definition_declared_webhook")
    op.execute(render_uninstall(_QUEUE))
