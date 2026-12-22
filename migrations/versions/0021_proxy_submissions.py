"""Record administrator proxy submissions with a reason (ADR-0083)."""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"

_SUBMITTED = (
    "(status = 'submitted' AND submitted_seq IS NOT NULL "
    "AND choice IS NOT DISTINCT FROM 'count' "
    "AND ((source = 'self' AND submitted_by_id IS NOT DISTINCT FROM actor_id "
    "AND reason IS NULL) "
    "OR (source = 'proxy' AND submitted_by_id IS NOT NULL "
    "AND submitted_by_id <> actor_id AND reason IS NOT NULL))) "
)
_OPEN = (
    "(status <> 'submitted' AND submitted_seq IS NULL AND choice IS NULL "
    "AND source IS NULL AND submitted_by_id IS NULL AND data_ref IS NULL "
    "AND reason IS NULL)"
)
_SELF_ONLY = (
    "(status = 'submitted' AND submitted_seq IS NOT NULL "
    "AND choice IS NOT DISTINCT FROM 'count' AND source IS NOT DISTINCT FROM 'self' "
    "AND submitted_by_id IS NOT DISTINCT FROM actor_id) "
    "OR (status <> 'submitted' AND submitted_seq IS NULL AND choice IS NULL "
    "AND source IS NULL AND submitted_by_id IS NULL AND data_ref IS NULL)"
)


def upgrade() -> None:
    """Accept proxy sources on submitted tasks, each with its reason."""
    op.add_column("task", sa.Column("reason", sa.Text))
    op.drop_constraint("task_submission", "task", type_="check")
    op.create_check_constraint("task_submission", "task", f"{_SUBMITTED}OR {_OPEN}")


def downgrade() -> None:
    """Refuse to drop proxy submissions, whose reasons the event log keeps."""
    op.execute("LOCK TABLE task IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM task WHERE source = 'proxy') THEN
                RAISE EXCEPTION 'Cannot drop stored proxy submissions';
            END IF;
        END $$
    """)
    op.drop_constraint("task_submission", "task", type_="check")
    op.create_check_constraint("task_submission", "task", _SELF_ONLY)
    op.drop_column("task", "reason")
