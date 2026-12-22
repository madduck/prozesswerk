"""Close a voting round as `quorum` (ADR-0062, ADR-0040).

The close reason is a database-enforced vocabulary (ADR-0031), so the check widens.
"""

from alembic import op

revision = "0029"
down_revision = "0028"

_BEFORE = (
    "(status = 'open' AND closed_at IS NULL AND close_reason IS NULL AND outcome IS NULL) "
    "OR (status = 'closed' AND closed_at IS NOT NULL "
    "AND close_reason IS NOT DISTINCT FROM 'completion' AND outcome IS NOT DISTINCT FROM 'ok')"
)
_AFTER = (
    "(status = 'open' AND closed_at IS NULL AND close_reason IS NULL AND outcome IS NULL) "
    "OR (status = 'closed' AND closed_at IS NOT NULL "
    "AND (close_reason IS NOT DISTINCT FROM 'completion' "
    "OR close_reason IS NOT DISTINCT FROM 'quorum') "
    "AND outcome IS NOT DISTINCT FROM 'ok')"
)


def upgrade() -> None:
    """Allow rounds that closed on quorum."""
    op.drop_constraint("activation_closure", "activation", type_="check")
    op.create_check_constraint("activation_closure", "activation", _AFTER)


def downgrade() -> None:
    """Refuse to discard voting closures, which events cannot rebuild as completions."""
    op.execute("LOCK TABLE activation IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM activation WHERE close_reason = 'quorum') THEN
                RAISE EXCEPTION 'Cannot drop voting closures';
            END IF;
        END $$
    """)
    op.drop_constraint("activation_closure", "activation", type_="check")
    op.create_check_constraint("activation_closure", "activation", _BEFORE)
