"""Allow audit events for account reactivation (ADR-0085)."""

from alembic import op

revision = "0023"
down_revision = "0022"

_PREVIOUS = (
    "'AdminBootstrapped', 'SessionRevoked', 'DefinitionDeployed', "
    "'GroupCreated', 'LocalUserCreated', 'MembershipAdded', 'MembershipRemoved', "
    "'UserDeactivated', 'PasswordChanged', 'GroupDeleted'"
)


def upgrade() -> None:
    """Allow the reactivation event."""
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type",
        "system_event",
        f"type IN ({_PREVIOUS}, 'UserReactivated')",
    )


def downgrade() -> None:
    """Refuse to discard existing reactivation events."""
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type",
        "system_event",
        f"type IN ({_PREVIOUS})",
    )
