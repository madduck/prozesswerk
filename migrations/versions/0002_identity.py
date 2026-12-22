"""Store identities and seed the Administrators group."""

from uuid import UUID

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    """Create the identity tables and one empty administrator group."""
    op.create_table(
        "user",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("display_name", sa.String(), nullable=False),
        sa.Column("email", sa.String()),
        sa.Column("is_active", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "identity",
        sa.Column("provider", sa.String(), primary_key=True),
        sa.Column("subject", sa.String(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
    )
    op.create_table(
        "local_credential",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id"), primary_key=True),
        sa.Column("password_hash", sa.String(), nullable=False),
    )
    groups = op.create_table(
        "group",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False, unique=True),
    )
    op.create_table(
        "group_membership",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id"), primary_key=True),
        sa.Column("group_id", sa.Uuid(), sa.ForeignKey("group.id"), primary_key=True),
        sa.Column(
            "source",
            sa.Enum(
                "local",
                "oidc",
                native_enum=False,
                create_constraint=True,
                name="membership_source",
            ),
            primary_key=True,
        ),
    )
    op.bulk_insert(
        groups,
        [
            {
                "id": UUID("ef93bbdc-acf2-4c79-85d5-501a719b38b6"),
                "name": "Administrators",
            }
        ],
    )


def downgrade() -> None:
    """Refuse to discard users and groups except the seeded Administrators group."""
    op.execute('LOCK TABLE "user", "group" IN ACCESS EXCLUSIVE MODE')
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM "user")
                OR EXISTS (SELECT FROM "group"
                    WHERE id <> 'ef93bbdc-acf2-4c79-85d5-501a719b38b6') THEN
                RAISE EXCEPTION 'Cannot drop stored users or groups';
            END IF;
        END $$
    """)
    op.drop_table("group_membership")
    op.drop_table("group")
    op.drop_table("local_credential")
    op.drop_table("identity")
    op.drop_table("user")
