"""Share local login failure counts across workers."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    """Create the counters and grant the runtime login access."""
    op.create_table(
        "login_failures",
        sa.Column("key", sa.LargeBinary(), primary_key=True),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), index=True, nullable=False),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON login_failures TO prozesswerk_app")


def downgrade() -> None:
    """Refuse to discard login counters, which lock accounts until they expire."""
    op.execute("LOCK TABLE login_failures IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM login_failures) THEN
                RAISE EXCEPTION 'Cannot drop login failure counters';
            END IF;
        END $$
    """)
    op.drop_table("login_failures")
