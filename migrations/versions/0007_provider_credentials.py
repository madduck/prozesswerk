"""Store encrypted refresh credentials independently of session digests."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade() -> None:
    """Create the server-only provider credential store."""
    op.create_table(
        "provider_credential",
        sa.Column(
            "session_id",
            sa.Uuid(),
            sa.ForeignKey("session.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("key_id", sa.String(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON provider_credential TO prozesswerk_app"
    )


def downgrade() -> None:
    """Drop the encrypted credentials. Provider sessions require a new login."""
    op.drop_table("provider_credential")
