"""Allow audit events for local administration."""

from alembic import op

revision = "0016"
down_revision = "0015"

_PREVIOUS = "'AdminBootstrapped', 'SessionRevoked', 'DefinitionDeployed'"


def upgrade() -> None:
    """Allow group, account and membership changes."""
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type",
        "system_event",
        f"type IN ({_PREVIOUS}, 'GroupCreated', 'LocalUserCreated', "
        "'MembershipAdded', 'MembershipRemoved')",
    )


def downgrade() -> None:
    """Refuse to discard existing administration events."""
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type", "system_event", f"type IN ({_PREVIOUS})"
    )
