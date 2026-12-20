"""Allow audit events for account deactivation."""

from alembic import op

revision = "0017"
down_revision = "0016"

_PREVIOUS = "'AdminBootstrapped', 'SessionRevoked', 'DefinitionDeployed'"
_ADMINISTRATION = (
    "'GroupCreated', 'LocalUserCreated', 'MembershipAdded', 'MembershipRemoved'"
)


def upgrade() -> None:
    """Allow the deactivation event."""
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type",
        "system_event",
        f"type IN ({_PREVIOUS}, {_ADMINISTRATION}, 'UserDeactivated')",
    )


def downgrade() -> None:
    """Refuse to discard existing deactivation events."""
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type",
        "system_event",
        f"type IN ({_PREVIOUS}, {_ADMINISTRATION})",
    )
