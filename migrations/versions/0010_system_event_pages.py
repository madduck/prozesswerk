"""Index system events in pagination order."""

from alembic import op

revision = "0010"
down_revision = "0009"


def upgrade() -> None:
    """Use event ID to break ties between simultaneous events."""
    op.create_index("ix_system_event_page", "system_event", ["occurred_at", "id"])


def downgrade() -> None:
    """Remove only the index, preserving every audit entry."""
    op.drop_index("ix_system_event_page", table_name="system_event")
