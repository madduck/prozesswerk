"""Allow readiness probes to inspect but not modify the current revision."""

from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade() -> None:
    """Grant runtime reads of the Alembic revision."""
    op.execute("GRANT SELECT ON alembic_version TO prozesswerk_app")


def downgrade() -> None:
    """Remove the runtime readiness grant."""
    op.execute("REVOKE SELECT ON alembic_version FROM prozesswerk_app")
