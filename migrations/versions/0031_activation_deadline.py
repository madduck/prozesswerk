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
    """Refuse to discard stored activation deadlines."""
    op.execute("LOCK TABLE activation IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM activation WHERE deadline_at IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot drop activation deadlines';
            END IF;
        END $$
    """)
    op.drop_column("activation", "deadline_at")
