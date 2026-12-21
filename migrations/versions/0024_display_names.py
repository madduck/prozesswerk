"""Allow audit events for local display name changes (ADR-0086)."""

from alembic import op

revision = "0024"
down_revision = "0023"

_PREVIOUS = (
    "'AdminBootstrapped', 'SessionRevoked', 'DefinitionDeployed', "
    "'GroupCreated', 'LocalUserCreated', 'MembershipAdded', 'MembershipRemoved', "
    "'UserDeactivated', 'PasswordChanged', 'GroupDeleted', 'UserReactivated'"
)


def upgrade() -> None:
    """Allow the display name change event."""
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type",
        "system_event",
        f"type IN ({_PREVIOUS}, 'DisplayNameChanged')",
    )


def downgrade() -> None:
    """Refuse to discard existing display name change events."""
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type",
        "system_event",
        f"type IN ({_PREVIOUS})",
    )
