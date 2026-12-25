"""Record where a browser goes when its sign-on fails (ADR-0122)."""

import sqlalchemy as sa
from alembic import op

revision = "0042"
down_revision = "0041"


def upgrade() -> None:
    """Add the column. Attempts that already started keep the JSON answer."""
    op.add_column("login_attempt", sa.Column("failure_to", sa.String(), nullable=True))


def downgrade() -> None:
    """Drop the column. Attempts are short-lived and need no restore."""
    op.drop_column("login_attempt", "failure_to")
