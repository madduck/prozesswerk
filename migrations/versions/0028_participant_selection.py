"""Name people in forms and choose later actors from them (ADR-0092)."""

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"

_BEFORE = (
    "kind = 'user_task' AND actor_source IN ('participant', 'starter') "
    "AND (actor_source = 'participant') = (participant IS NOT NULL)"
)
_AFTER = (
    "kind = 'user_task' AND actor_source IN ('participant', 'starter', 'field') "
    "AND (actor_source = 'participant') = (participant IS NOT NULL)"
)


def upgrade() -> None:
    """Allow field-chosen activations and record the people a run names."""
    op.drop_constraint("activation_kind_source", "activation", type_="check")
    op.create_check_constraint("activation_kind_source", "activation", _AFTER)
    op.create_table(
        "run_participant",
        sa.Column("run_id", sa.Uuid, sa.ForeignKey("run.id"), primary_key=True),
        sa.Column("user_id", sa.Uuid, sa.ForeignKey("user.id"), primary_key=True),
        sa.Column("first_seq", sa.Integer, nullable=False),
        sa.CheckConstraint("first_seq > 0", name="run_participant_seq"),
    )
    op.execute("GRANT SELECT, INSERT ON run_participant TO prozesswerk_app")


def downgrade() -> None:
    """Drop the named-people projection, which events can rebuild (ADR-0013).

    The old activation rule fails on field-chosen activations, so the downgrade
    stops there if any exist.
    """
    op.drop_table("run_participant")
    op.drop_constraint("activation_kind_source", "activation", type_="check")
    op.create_check_constraint("activation_kind_source", "activation", _BEFORE)
