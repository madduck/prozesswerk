"""Let completed runs be archived with their completion time (ADR-0087)."""

from alembic import op

revision = "0045"
down_revision = "0044"

_BEFORE = "(status = 'completed') = (completed_at IS NOT NULL)"


def _completion(rule: str) -> None:
    op.drop_constraint("run_completion", "run", type_="check")
    op.create_check_constraint("run_completion", "run", rule)


def upgrade() -> None:
    """Accept an archived run with or without a completion time."""
    _completion(f"status = 'archived' OR {_BEFORE}")


def downgrade() -> None:
    """Restore the rule, which refuses while an archived completed run exists."""
    _completion(_BEFORE)
