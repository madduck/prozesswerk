"""Allow the run's starter as a step actor (ADR-0092)."""

from alembic import op

revision = "0027"
down_revision = "0026"

_PARTICIPANT_ONLY = "kind = 'user_task' AND actor_source = 'participant'"
_SOURCES = (
    "kind = 'user_task' AND actor_source IN ('participant', 'starter') "
    "AND (actor_source = 'participant') = (participant IS NOT NULL)"
)


def upgrade() -> None:
    """Allow starter activations, which have no declared participant."""
    op.alter_column("activation", "participant", nullable=True)
    op.drop_constraint("activation_kind_source", "activation", type_="check")
    op.create_check_constraint("activation_kind_source", "activation", _SOURCES)


def downgrade() -> None:
    """Refuse to discard starter activations, which the old rule cannot hold."""
    op.drop_constraint("activation_kind_source", "activation", type_="check")
    op.create_check_constraint(
        "activation_kind_source", "activation", _PARTICIPANT_ONLY
    )
    op.alter_column("activation", "participant", nullable=False)
