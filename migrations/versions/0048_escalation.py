"""Escalate steps whose due date has passed (ADR-0131)."""

import sqlalchemy as sa
from alembic import op

revision = "0048"
down_revision = "0047"

_STEPS_BEFORE = (
    "StepActivated",
    "TaskCreated",
    "TaskSubmitted",
    "ActivationClosed",
    "StepCompleted",
)
_BEFORE = (
    "RunStarted",
    *_STEPS_BEFORE,
    "RunCompleted",
    "RunCancelled",
    "RunArchived",
    "RunRenamed",
    "RunReverted",
    "RevertUndone",
)
_NEW = "EscalationFired"


def _event_types(names: tuple[str, ...], steps: tuple[str, ...]) -> None:
    """Accept these types in the event log and in declared webhooks."""
    listed = ", ".join(f"'{name}'" for name in names)
    op.drop_constraint("event_type", "event", type_="check")
    op.create_check_constraint("event_type", "event", f"type IN ({listed})")
    entry = rf"({'|'.join(names)}|({'|'.join(steps)})::\S+)"
    table, name = "definition_declared_webhook", "definition_declared_webhook_events"
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(
        name,
        table,
        "array_position(event_types, NULL) IS NULL "
        f"AND array_to_string(event_types, ' ') ~ '^{entry}( {entry})*$'",
    )


def _closure(reasons: str) -> None:
    op.drop_constraint("activation_closure", "activation", type_="check")
    op.create_check_constraint(
        "activation_closure",
        "activation",
        "(status = 'open' AND closed_at IS NULL AND close_reason IS NULL "
        "AND outcome IS NULL) "
        "OR (status = 'closed' AND closed_at IS NOT NULL "
        f"AND close_reason IS NOT NULL AND close_reason IN ({reasons}) "
        "AND outcome IS NOT NULL AND outcome IN ('ok', 'veto', 'expired'))",
    )


def upgrade() -> None:
    """Record which strategy waits for a due date, and who only gets a step then."""
    op.add_column("activation", sa.Column("escalation", sa.Integer(), nullable=True))
    op.add_column(
        "activation",
        sa.Column(
            "opened_late", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.create_check_constraint(
        "activation_escalation",
        "activation",
        "escalation IS NULL OR (escalation >= 0 AND deadline_at IS NOT NULL)",
    )
    op.create_index(
        "activation_escalations",
        "activation",
        ["deadline_at"],
        postgresql_where=sa.text(
            "status = 'open' AND reverted_seq IS NULL AND escalation IS NOT NULL"
        ),
    )
    op.add_column(
        "definition_participant",
        sa.Column(
            "on_escalation", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    _closure("'completion', 'quorum', 'answered', 'manual_close', 'deadline'")
    _event_types((*_BEFORE, _NEW), (*_STEPS_BEFORE, _NEW))


def downgrade() -> None:
    """Refuse to discard strategies that wait or have applied."""
    op.execute(
        "LOCK TABLE activation, definition_participant, event, "
        "definition_declared_webhook, definition_file IN ACCESS EXCLUSIVE MODE"
    )
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM event WHERE type = 'EscalationFired')
                OR EXISTS (SELECT FROM activation WHERE escalation IS NOT NULL)
                OR EXISTS (SELECT FROM definition_participant WHERE on_escalation)
                -- A timer that ends its step, or any strategy.
                OR EXISTS (
                    SELECT FROM definition_file WHERE path = 'process.bpmn'
                    AND encode(content, 'escape') ~
                    '[:]escalation|boundaryEvent\\s(?![^>]*cancelActivity="false")'
                )
            THEN
                RAISE EXCEPTION 'Cannot drop escalations';
            END IF;
        END $$
    """)
    _event_types(_BEFORE, _STEPS_BEFORE)
    _closure("'completion', 'quorum', 'answered', 'manual_close'")
    op.drop_column("definition_participant", "on_escalation")
    op.drop_index("activation_escalations", "activation")
    op.drop_constraint("activation_escalation", "activation", type_="check")
    op.drop_column("activation", "opened_late")
    op.drop_column("activation", "escalation")
