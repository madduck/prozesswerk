"""Keep date suggestions with their activation (ADR-0113)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0038"
down_revision = "0037"


def upgrade() -> None:
    """Existing activations have no suggestions."""
    op.add_column("activation", sa.Column("date_defaults", JSONB, nullable=True))


def downgrade() -> None:
    """Keep the dates that actors have already seen."""
    op.execute("LOCK TABLE activation IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM activation WHERE date_defaults IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot drop activation date defaults';
            END IF;
        END $$
    """)
    op.drop_column("activation", "date_defaults")
