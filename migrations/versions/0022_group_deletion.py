"""Allow audit events for deleted groups (ADR-0084)."""

from alembic import op

revision = "0022"
down_revision = "0021"

_PREVIOUS = (
    "'AdminBootstrapped', 'SessionRevoked', 'DefinitionDeployed', "
    "'GroupCreated', 'LocalUserCreated', 'MembershipAdded', 'MembershipRemoved', "
    "'UserDeactivated', 'PasswordChanged'"
)


def upgrade() -> None:
    """Allow the group deletion event, and let the application delete groups."""
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type",
        "system_event",
        f"type IN ({_PREVIOUS}, 'GroupDeleted')",
    )
    op.execute('GRANT DELETE ON "group" TO prozesswerk_app')


def downgrade() -> None:
    """Refuse to discard existing group deletion events."""
    op.execute("LOCK TABLE system_event IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM system_event WHERE type = 'GroupDeleted') THEN
                RAISE EXCEPTION 'Cannot drop group deletion events';
            END IF;
        END $$
    """)
    op.execute('REVOKE DELETE ON "group" FROM prozesswerk_app')
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type",
        "system_event",
        f"type IN ({_PREVIOUS})",
    )
