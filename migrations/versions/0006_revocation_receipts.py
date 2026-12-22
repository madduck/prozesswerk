"""Persist results of administrator revocation requests."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade() -> None:
    """Scope each request key to one administrator and this operation."""
    op.create_table(
        "revocation_receipt",
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("user.id"), primary_key=True),
        sa.Column("key", sa.String(), primary_key=True),
        sa.Column("request_hash", sa.LargeBinary(), nullable=False),
        sa.Column("revoked", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), index=True, nullable=False),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON revocation_receipt TO prozesswerk_app")


def downgrade() -> None:
    """Refuse to discard revocation receipts, which replay a stored answer."""
    op.execute("LOCK TABLE revocation_receipt IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM revocation_receipt) THEN
                RAISE EXCEPTION 'Cannot drop revocation receipts';
            END IF;
        END $$
    """)
    op.drop_table("revocation_receipt")
