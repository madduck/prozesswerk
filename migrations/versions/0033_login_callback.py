"""Record the callback each login attempt started with (ADR-0104)."""

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"


def upgrade() -> None:
    """Clear pending attempts, which expire in ten minutes, then add the column."""
    op.execute("DELETE FROM login_attempt")
    op.add_column(
        "login_attempt", sa.Column("redirect_uri", sa.String(), nullable=False)
    )


def downgrade() -> None:
    """Drop the column. Pending attempts are short-lived and need no restore."""
    op.drop_column("login_attempt", "redirect_uri")
