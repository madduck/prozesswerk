"""Short-lived encrypted provider device grants."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade() -> None:
    """Persist polling state across API workers."""
    op.create_table(
        "device_grant",
        sa.Column("digest", sa.LargeBinary(), primary_key=True),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("key_id", sa.String(), nullable=False),
        sa.Column("interval", sa.Integer(), nullable=False),
        sa.Column("next_poll", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_device_grant_expires_at", "device_grant", ["expires_at"])
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON device_grant TO prozesswerk_app"
    )


def downgrade() -> None:
    """Refuse to discard unfinished device logins, which users can still complete."""
    op.execute("LOCK TABLE device_grant IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM device_grant) THEN
                RAISE EXCEPTION 'Cannot drop unfinished device logins';
            END IF;
        END $$
    """)
    op.drop_table("device_grant")
