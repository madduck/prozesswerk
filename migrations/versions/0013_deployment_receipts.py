"""Record deployments and their retry keys in the same transaction."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade() -> None:
    """Permit deployment events and store references to immutable results."""
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type",
        "system_event",
        "type IN ('AdminBootstrapped', 'SessionRevoked', 'DefinitionDeployed')",
    )
    op.alter_column("system_event", "type", type_=sa.String(18))
    op.create_table(
        "deployment_receipt",
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("user.id"), primary_key=True),
        sa.Column("key", sa.Uuid(), primary_key=True),
        sa.Column(
            "definition_id", sa.Uuid(), sa.ForeignKey("definition.id"), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON deployment_receipt TO prozesswerk_app"
    )


def downgrade() -> None:
    """Refuse while deployment receipts or deployment events exist."""
    op.execute("LOCK TABLE deployment_receipt IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM deployment_receipt) THEN
                RAISE EXCEPTION 'Cannot drop deployment receipts';
            END IF;
        END $$
    """)
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type",
        "system_event",
        "type IN ('AdminBootstrapped', 'SessionRevoked')",
    )
    op.alter_column("system_event", "type", type_=sa.String(17))
    op.drop_table("deployment_receipt")
