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
    """Refuse to discard stored provider credentials."""
    op.execute("LOCK TABLE provider_credential IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM provider_credential) THEN
                RAISE EXCEPTION 'Cannot drop stored provider credentials';
            END IF;
        END $$
    """)
    op.drop_table("provider_credential")
