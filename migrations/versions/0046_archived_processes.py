"""Record archived processes and who archived or restored them (ADR-0128)."""

import sqlalchemy as sa
from alembic import op

revision = "0046"
down_revision = "0045"

_PREVIOUS = (
    "'AdminBootstrapped', 'SessionRevoked', 'DefinitionDeployed', "
    "'GroupCreated', 'LocalUserCreated', 'MembershipAdded', 'MembershipRemoved', "
    "'UserDeactivated', 'PasswordChanged', 'GroupDeleted', 'UserReactivated', "
    "'DisplayNameChanged', 'WebhookCreated', 'WebhookChanged', 'WebhookDeleted'"
)


def _audit_types(allowed: str) -> None:
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type", "system_event", f"type IN ({allowed})"
    )


def upgrade() -> None:
    """Create the table and allow its audit events."""
    op.create_table("archived_process", sa.Column("name", sa.Text, primary_key=True))
    op.execute("GRANT SELECT, INSERT, DELETE ON archived_process TO prozesswerk_app")
    _audit_types(f"{_PREVIOUS}, 'ProcessArchived', 'ProcessRestored'")


def downgrade() -> None:
    """Refuse while a process is archived, or such an audit event exists."""
    op.execute("LOCK TABLE archived_process IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM archived_process) THEN
                RAISE EXCEPTION 'Cannot drop archived processes';
            END IF;
        END $$
    """)
    _audit_types(_PREVIOUS)
    op.drop_table("archived_process")
