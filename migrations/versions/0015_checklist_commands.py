"""Record task creation and replay checklist command results."""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"


def upgrade() -> None:
    """Keep retry results separate from the event stream and form values."""
    op.drop_constraint("event_type", "event", type_="check")
    op.create_check_constraint(
        "event_type",
        "event",
        "type IN ('RunStarted', 'StepActivated', 'TaskCreated', 'TaskSubmitted', 'ActivationClosed', 'StepCompleted', 'RunCompleted')",
    )
    op.create_table(
        "command_receipt",
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("user.id"), primary_key=True),
        sa.Column("operation", sa.Text, primary_key=True),
        sa.Column("key", sa.Uuid(), primary_key=True),
        sa.Column("fingerprint", sa.LargeBinary, nullable=False),
        sa.Column("result", sa.JSON, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON command_receipt TO prozesswerk_app")


def downgrade() -> None:
    """Refuse while command receipts or task creation events exist."""
    op.execute("LOCK TABLE command_receipt IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM command_receipt) THEN
                RAISE EXCEPTION 'Cannot drop command receipts';
            END IF;
        END $$
    """)
    op.drop_constraint("event_type", "event", type_="check")
    op.create_check_constraint(
        "event_type",
        "event",
        "type IN ('RunStarted', 'StepActivated', 'TaskSubmitted', 'ActivationClosed', 'StepCompleted', 'RunCompleted')",
    )
    op.drop_table("command_receipt")
