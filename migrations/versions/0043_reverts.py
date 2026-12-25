"""Set activations aside for reverts, and record both events (ADR-0124)."""

import sqlalchemy as sa
from alembic import op

revision = "0043"
down_revision = "0042"

_STEP_EVENTS = (
    "StepActivated",
    "TaskCreated",
    "TaskSubmitted",
    "ActivationClosed",
    "StepCompleted",
)
_BEFORE = (
    "RunStarted",
    *_STEP_EVENTS,
    "RunCompleted",
    "RunCancelled",
    "RunArchived",
    "RunRenamed",
)
_AFTER = (*_BEFORE, "RunReverted", "RevertUndone")
_INDEX = "activation_open_step"


def _event_types(names: tuple[str, ...]) -> None:
    """Accept these types in the event log and in declared webhooks."""
    listed = ", ".join(f"'{name}'" for name in names)
    op.drop_constraint("event_type", "event", type_="check")
    op.create_check_constraint("event_type", "event", f"type IN ({listed})")
    entry = rf"({'|'.join(names)}|({'|'.join(_STEP_EVENTS)})::\S+)"
    table, name = "definition_declared_webhook", "definition_declared_webhook_events"
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(
        name,
        table,
        "array_position(event_types, NULL) IS NULL "
        f"AND array_to_string(event_types, ' ') ~ '^{entry}( {entry})*$'",
    )


def _open_steps(where: str) -> None:
    op.drop_index(_INDEX, "activation")
    op.create_index(
        _INDEX,
        "activation",
        ["run_id", "step_id"],
        unique=True,
        postgresql_where=sa.text(where),
    )


def upgrade() -> None:
    """Add the mark, and count only unmarked activations as open."""
    op.add_column("activation", sa.Column("reverted_seq", sa.Integer(), nullable=True))
    _open_steps("status = 'open' AND reverted_seq IS NULL")
    _event_types(_AFTER)


def downgrade() -> None:
    """Refuse to discard reverts, which decide which activations count."""
    op.execute(
        "LOCK TABLE activation, event, definition_declared_webhook "
        "IN ACCESS EXCLUSIVE MODE"
    )
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (
                SELECT FROM event WHERE type IN ('RunReverted', 'RevertUndone')
            ) THEN
                RAISE EXCEPTION 'Cannot drop reverts';
            END IF;
        END $$
    """)
    _event_types(_BEFORE)
    _open_steps("status = 'open'")
    op.drop_column("activation", "reverted_seq")
