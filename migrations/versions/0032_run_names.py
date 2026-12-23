"""Name runs and record renames (ADR-0102)."""

import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"

_RUN_EVENTS = (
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


def _in(names: tuple[str, ...]) -> str:
    return ", ".join(f"'{name}'" for name in names)


def upgrade() -> None:
    """Add the optional name and allow the rename event in both lists."""
    op.add_column("run", sa.Column("name", sa.Text(), nullable=True))
    op.execute("GRANT UPDATE (name) ON run TO prozesswerk_app")
    op.create_check_constraint(
        "run_name", "run", "name IS NULL OR char_length(name) BETWEEN 1 AND 120"
    )
    op.drop_constraint("event_type", "event", type_="check")
    op.create_check_constraint(
        "event_type",
        "event",
        f"type IN ({_in((*_RUN_EVENTS, 'RunRenamed'))})",
    )
    op.drop_constraint(
        "definition_declared_webhook_events",
        "definition_declared_webhook",
        type_="check",
    )
    op.create_check_constraint(
        "definition_declared_webhook_events",
        "definition_declared_webhook",
        f"cardinality(event_types) > 0 AND event_types <@ ARRAY[{_in((*_RUN_EVENTS, 'RunRenamed'))}]::text[]",
    )


def downgrade() -> None:
    """Refuse to discard run names and rename events, then restore the lists."""
    op.execute(
        "LOCK TABLE run, event, definition_declared_webhook IN ACCESS EXCLUSIVE MODE"
    )
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM run WHERE name IS NOT NULL)
                OR EXISTS (SELECT FROM event WHERE type = 'RunRenamed') THEN
                RAISE EXCEPTION 'Cannot drop run names';
            END IF;
        END $$
    """)
    op.drop_constraint(
        "definition_declared_webhook_events",
        "definition_declared_webhook",
        type_="check",
    )
    op.create_check_constraint(
        "definition_declared_webhook_events",
        "definition_declared_webhook",
        f"cardinality(event_types) > 0 AND event_types <@ ARRAY[{_in(_RUN_EVENTS)}]::text[]",
    )
    op.drop_constraint("event_type", "event", type_="check")
    op.create_check_constraint("event_type", "event", f"type IN ({_in(_RUN_EVENTS)})")
    op.drop_constraint("run_name", "run", type_="check")
    op.execute("REVOKE UPDATE (name) ON run FROM prozesswerk_app")
    op.drop_column("run", "name")
