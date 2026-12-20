"""Allow audit events for local password changes."""

from alembic import op

revision = "0018"
down_revision = "0017"

_PREVIOUS = "'AdminBootstrapped', 'SessionRevoked', 'DefinitionDeployed'"
_ADMINISTRATION = (
    "'GroupCreated', 'LocalUserCreated', 'MembershipAdded', 'MembershipRemoved'"
)
_DEACTIVATION = "'UserDeactivated'"


def upgrade() -> None:
    """Allow the password change event."""
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type",
        "system_event",
        f"type IN ({_PREVIOUS}, {_ADMINISTRATION}, {_DEACTIVATION}, 'PasswordChanged')",
    )


def downgrade() -> None:
    """Refuse to discard existing password change events."""
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type",
        "system_event",
        f"type IN ({_PREVIOUS}, {_ADMINISTRATION}, {_DEACTIVATION})",
    )
