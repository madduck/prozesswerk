"""Add the nullable deadline of an activation (ADR-0022, ADR-0028)."""

import sqlalchemy as sa
from alembic import op

revision = "0031"
down_revision = "0030"


def upgrade() -> None:
    """Add the column. Nothing writes it until boundary timers are built."""
    op.add_column(
        "activation",
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """Drop the column. Only timers write it, and none exist yet."""
    op.drop_column("activation", "deadline_at")
