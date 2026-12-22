"""Allow archived runs and their event (ADR-0087)."""

from alembic import op

revision = "0026"
down_revision = "0025"


def upgrade() -> None:
    """Allow the archived status and the archiving event."""
    op.drop_constraint("run_status", "run", type_="check")
    op.create_check_constraint(
        "run_status",
        "run",
        "status IN ('running', 'completed', 'cancelled', 'archived')",
    )
    op.drop_constraint("event_type", "event", type_="check")
    op.create_check_constraint(
        "event_type",
        "event",
        "type IN ('RunStarted', 'StepActivated', 'TaskCreated', 'TaskSubmitted', 'ActivationClosed', 'StepCompleted', 'RunCompleted', 'RunCancelled', 'RunArchived')",
    )


def downgrade() -> None:
    """Refuse to discard archived runs and their archiving events."""
    op.execute("LOCK TABLE run, event IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM run WHERE status = 'archived')
                OR EXISTS (SELECT FROM event WHERE type = 'RunArchived') THEN
                RAISE EXCEPTION 'Cannot drop archived runs';
            END IF;
        END $$
    """)
    op.drop_constraint("event_type", "event", type_="check")
    op.create_check_constraint(
        "event_type",
        "event",
        "type IN ('RunStarted', 'StepActivated', 'TaskCreated', 'TaskSubmitted', 'ActivationClosed', 'StepCompleted', 'RunCompleted', 'RunCancelled')",
    )
    op.drop_constraint("run_status", "run", type_="check")
    op.create_check_constraint(
        "run_status",
        "run",
        "status IN ('running', 'completed', 'cancelled')",
    )
