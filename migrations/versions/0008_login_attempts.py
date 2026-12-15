"""One-use browser login requests."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    """Grant the runtime only the operations needed to start and consume login."""
    op.create_table(
        "login_attempt",
        sa.Column("digest", sa.LargeBinary(), primary_key=True),
        sa.Column("nonce", sa.String(), nullable=False),
        sa.Column("return_to", sa.String(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_login_attempt_expires_at", "login_attempt", ["expires_at"])
    op.execute("GRANT SELECT, INSERT, DELETE ON login_attempt TO prozesswerk_app")


def downgrade() -> None:
    """Discard unfinished authorisation requests, preserving existing sessions."""
    op.drop_table("login_attempt")
