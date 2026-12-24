"""Let versions of a process share content, so older content can return (ADR-0014)."""

from alembic import op

revision = "0034"
down_revision = "0033"

_CONSTRAINT = "definition_bundle_hash_key"


def upgrade() -> None:
    """Drop the unique constraint on the bundle hash."""
    op.drop_constraint(_CONSTRAINT, "definition", type_="unique")


def downgrade() -> None:
    """Restore the constraint, which refuses while two versions share content."""
    op.create_unique_constraint(_CONSTRAINT, "definition", ["bundle_hash"])
