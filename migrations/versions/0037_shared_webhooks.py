"""Replace webhook bindings with webhooks that definitions share (ADR-0112).

Bindings are not migrated. Their secrets are sealed for a process and a name, and
one name can have a different URL in each process.
"""

import sqlalchemy as sa
from alembic import op

revision = "0037"
down_revision = "0036"

_PREVIOUS = (
    "'AdminBootstrapped', 'SessionRevoked', 'DefinitionDeployed', "
    "'GroupCreated', 'LocalUserCreated', 'MembershipAdded', 'MembershipRemoved', "
    "'UserDeactivated', 'PasswordChanged', 'GroupDeleted', 'UserReactivated', "
    "'DisplayNameChanged'"
)


def _audit_types(allowed: str) -> None:
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type", "system_event", f"type IN ({allowed})"
    )


def upgrade() -> None:
    """Drop the bindings, create the webhooks and allow their audit events."""
    op.drop_table("webhook_binding")
    op.create_table(
        "webhook",
        sa.Column("name", sa.Text, primary_key=True),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("process_name", sa.Text, nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("name ~ '^[a-z][a-z0-9-]{0,62}$'", name="webhook_name"),
    )
    op.create_table(
        "webhook_value",
        sa.Column(
            "webhook_name",
            sa.Text,
            sa.ForeignKey("webhook.name", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("kind", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, primary_key=True),
        sa.Column("value", sa.Text, nullable=True),
        sa.Column("ciphertext", sa.LargeBinary, nullable=True),
        sa.Column("key_id", sa.Text, nullable=True),
        sa.CheckConstraint(
            "kind IN ('signing', 'bearer', 'header', 'query')",
            name="webhook_value_kind",
        ),
        sa.CheckConstraint(
            "(value IS NULL) = (ciphertext IS NOT NULL) "
            "AND (ciphertext IS NULL) = (key_id IS NULL)",
            name="webhook_value_sealed",
        ),
        sa.CheckConstraint(
            "kind IN ('header', 'query') OR (name = '' AND ciphertext IS NOT NULL)",
            name="webhook_value_secret_kinds",
        ),
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON webhook, webhook_value "
        "TO prozesswerk_app"
    )
    _audit_types(f"{_PREVIOUS}, 'WebhookCreated', 'WebhookChanged', 'WebhookDeleted'")


def downgrade() -> None:
    """Refuse while webhooks or their audit events exist, then restore bindings."""
    op.execute("LOCK TABLE webhook IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM webhook) THEN
                RAISE EXCEPTION 'Cannot drop webhooks';
            END IF;
        END $$
    """)
    _audit_types(_PREVIOUS)
    op.drop_table("webhook_value")
    op.drop_table("webhook")
    op.create_table(
        "webhook_binding",
        sa.Column("process_name", sa.Text, primary_key=True),
        sa.Column("webhook_name", sa.Text, primary_key=True),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("secret_ciphertext", sa.LargeBinary, nullable=False),
        sa.Column("key_id", sa.Text, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON webhook_binding TO prozesswerk_app"
    )
