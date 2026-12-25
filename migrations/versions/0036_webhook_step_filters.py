"""Let a declared webhook select the steps of an event (ADR-0112)."""

from alembic import op

revision = "0036"
down_revision = "0035"

_TABLE = "definition_declared_webhook"
_NAME = "definition_declared_webhook_events"
_STEP_EVENTS = (
    "StepActivated",
    "TaskCreated",
    "TaskSubmitted",
    "ActivationClosed",
    "StepCompleted",
)
_RUN_EVENTS = (
    "RunStarted",
    *_STEP_EVENTS,
    "RunCompleted",
    "RunCancelled",
    "RunArchived",
    "RunRenamed",
)
_ENTRY = rf"({'|'.join(_RUN_EVENTS)}|({'|'.join(_STEP_EVENTS)})::\S+)"


def upgrade() -> None:
    """Accept a step ID after the event types that name a step."""
    op.drop_constraint(_NAME, _TABLE, type_="check")
    op.create_check_constraint(
        _NAME,
        _TABLE,
        "array_position(event_types, NULL) IS NULL "
        f"AND array_to_string(event_types, ' ') ~ '^{_ENTRY}( {_ENTRY})*$'",
    )


def downgrade() -> None:
    """Restore the plain list. The constraint refuses rows that select a step."""
    op.drop_constraint(_NAME, _TABLE, type_="check")
    events = ", ".join(f"'{name}'" for name in _RUN_EVENTS)
    op.create_check_constraint(
        _NAME,
        _TABLE,
        f"cardinality(event_types) > 0 AND event_types <@ ARRAY[{events}]::text[]",
    )
