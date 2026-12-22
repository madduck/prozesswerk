"""Allow cancelled runs and their event (ADR-0087)."""

from alembic import op

revision = "0025"
down_revision = "0024"


def upgrade() -> None:
    """Allow the cancelled status and the cancellation event."""
    op.drop_constraint("run_status", "run", type_="check")
    op.create_check_constraint(
        "run_status", "run", "status IN ('running', 'completed', 'cancelled')"
    )
    op.drop_constraint("event_type", "event", type_="check")
    op.create_check_constraint(
        "event_type",
        "event",
        "type IN ('RunStarted', 'StepActivated', 'TaskCreated', 'TaskSubmitted', 'ActivationClosed', 'StepCompleted', 'RunCompleted', 'RunCancelled')",
    )


def downgrade() -> None:
    """Refuse to discard cancelled runs and their cancellation events."""
    op.execute("LOCK TABLE run, event IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM run WHERE status = 'cancelled')
                OR EXISTS (SELECT FROM event WHERE type = 'RunCancelled') THEN
                RAISE EXCEPTION 'Cannot drop cancelled runs';
            END IF;
        END $$
    """)
    op.drop_constraint("event_type", "event", type_="check")
    op.create_check_constraint(
        "event_type",
        "event",
        "type IN ('RunStarted', 'StepActivated', 'TaskCreated', 'TaskSubmitted', 'ActivationClosed', 'StepCompleted', 'RunCompleted')",
    )
    op.drop_constraint("run_status", "run", type_="check")
    op.create_check_constraint(
        "run_status", "run", "status IN ('running', 'completed')"
    )
