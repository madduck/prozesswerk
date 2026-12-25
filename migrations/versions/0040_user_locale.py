"""Store the language an account holder chose (ADR-0118)."""

import sqlalchemy as sa
from alembic import op

revision = "0040"
down_revision = "0039"


def upgrade() -> None:
    """Add the language. Existing accounts have made no choice."""
    op.add_column("user", sa.Column("locale", sa.String, nullable=True))


def downgrade() -> None:
    """Refuse to discard languages that people chose."""
    op.execute('LOCK TABLE "user" IN ACCESS EXCLUSIVE MODE')
    op.execute(
        """
        DO $$ BEGIN
            IF EXISTS (SELECT FROM "user" WHERE locale IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot drop user languages';
            END IF;
        END $$
        """
    )
    op.drop_column("user", "locale")
