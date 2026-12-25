"""Store the settings each interface keeps for a person (ADR-0119)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0041"
down_revision = "0040"


def upgrade() -> None:
    """Add one row of settings per person and interface."""
    op.create_table(
        "user_preferences",
        sa.Column("user_id", sa.Uuid, sa.ForeignKey("user.id"), primary_key=True),
        sa.Column("client", sa.String, primary_key=True),
        sa.Column("data", JSONB, nullable=False),
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON user_preferences TO prozesswerk_app"
    )


def downgrade() -> None:
    """Refuse to discard settings that people chose."""
    op.execute("LOCK TABLE user_preferences IN ACCESS EXCLUSIVE MODE")
    op.execute(
        """
        DO $$ BEGIN
            IF EXISTS (SELECT FROM user_preferences) THEN
                RAISE EXCEPTION 'Cannot drop user preferences';
            END IF;
        END $$
        """
    )
    op.drop_table("user_preferences")
