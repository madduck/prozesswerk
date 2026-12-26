"""Let an actor block a step, and end a vote that everyone answered (ADR-0127)."""

from alembic import op

revision = "0044"
down_revision = "0043"


def _closure(reasons: str, outcomes: str) -> str:
    return (
        "(status = 'open' AND closed_at IS NULL AND close_reason IS NULL "
        "AND outcome IS NULL) "
        "OR (status = 'closed' AND closed_at IS NOT NULL "
        f"AND close_reason IS NOT NULL AND close_reason IN ({reasons}) "
        f"AND outcome IS NOT NULL AND outcome IN ({outcomes}))"
    )


def _submission(choice: str, own: str) -> str:
    return (
        "(status = 'submitted' AND submitted_seq IS NOT NULL "
        f"AND {choice} "
        "AND ((source = 'self' AND submitted_by_id IS NOT DISTINCT FROM actor_id "
        f"AND {own}) "
        "OR (source = 'proxy' AND submitted_by_id IS NOT NULL "
        "AND submitted_by_id <> actor_id AND reason IS NOT NULL))) "
        "OR (status <> 'submitted' AND submitted_seq IS NULL AND choice IS NULL "
        "AND source IS NULL AND submitted_by_id IS NULL AND data_ref IS NULL "
        "AND reason IS NULL)"
    )


def _replace(name: str, table: str, rule: str) -> None:
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, rule)


def upgrade() -> None:
    """Accept blocks, their outcome and the new way for a vote to end."""
    _replace(
        "activation_closure",
        "activation",
        _closure("'completion', 'quorum', 'answered'", "'ok', 'veto'"),
    )
    _replace(
        "task_submission",
        "task",
        _submission(
            "choice IS NOT NULL AND choice IN ('count', 'veto')",
            "(reason IS NULL) = (choice = 'count')",
        ),
    )


def downgrade() -> None:
    """Refuse to discard blocks, which decide how a run went on."""
    op.execute("LOCK TABLE activation, task IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM task WHERE choice = 'veto') THEN
                RAISE EXCEPTION 'Cannot drop blocks';
            END IF;
        END $$
    """)
    _replace(
        "activation_closure", "activation", _closure("'completion', 'quorum'", "'ok'")
    )
    _replace(
        "task_submission",
        "task",
        _submission("choice IS NOT DISTINCT FROM 'count'", "reason IS NULL"),
    )
