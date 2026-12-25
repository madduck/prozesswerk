"""Rename run participants to appointees (ADR-0109)."""

from alembic import op

revision = "0035"
down_revision = "0034"

_CONSTRAINTS = ("pkey", "run_id_fkey", "user_id_fkey", "seq")


def _rename(old: str, new: str) -> None:
    op.rename_table(old, new)
    for name in _CONSTRAINTS:
        op.execute(f"ALTER TABLE {new} RENAME CONSTRAINT {old}_{name} TO {new}_{name}")


def upgrade() -> None:
    """Rename the table and its constraints. Grants follow the table."""
    _rename("run_participant", "run_appointee")


def downgrade() -> None:
    """Restore the old names."""
    _rename("run_appointee", "run_participant")
