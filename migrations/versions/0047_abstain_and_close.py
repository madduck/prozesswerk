"""Let an actor abstain, and a named person close a vote (ADR-0129)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "0047"
down_revision = "0046"


def _closure(reasons: str, outcomes: str) -> str:
    return (
        "(status = 'open' AND closed_at IS NULL AND close_reason IS NULL "
        "AND outcome IS NULL) "
        "OR (status = 'closed' AND closed_at IS NOT NULL "
        f"AND close_reason IS NOT NULL AND close_reason IN ({reasons}) "
        f"AND outcome IS NOT NULL AND outcome IN ({outcomes}))"
    )


def _submission(choices: str, own: str) -> str:
    return (
        "(status = 'submitted' AND submitted_seq IS NOT NULL "
        f"AND choice IS NOT NULL AND choice IN ({choices}) "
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
    """Accept abstentions, closing by hand and votes that fall short."""
    op.add_column("activation", sa.Column("closers", ARRAY(sa.Uuid), nullable=True))
    op.create_index(
        "activation_closers",
        "activation",
        ["closers"],
        postgresql_using="gin",
        postgresql_where=sa.text("closers IS NOT NULL"),
    )
    _replace(
        "activation_closure",
        "activation",
        _closure(
            "'completion', 'quorum', 'answered', 'manual_close'",
            "'ok', 'veto', 'expired'",
        ),
    )
    _replace(
        "task_submission",
        "task",
        _submission(
            "'count', 'note', 'veto'",
            "(choice = 'note' OR (reason IS NULL) = (choice = 'count'))",
        ),
    )


def downgrade() -> None:
    """Refuse to discard abstentions and votes that someone closes."""
    op.execute("LOCK TABLE activation, task IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM task WHERE choice = 'note')
                OR EXISTS (SELECT FROM activation WHERE closers IS NOT NULL)
            THEN
                RAISE EXCEPTION 'Cannot drop abstentions or closers';
            END IF;
        END $$
    """)
    _replace(
        "activation_closure",
        "activation",
        _closure("'completion', 'quorum', 'answered'", "'ok', 'veto'"),
    )
    _replace(
        "task_submission",
        "task",
        _submission("'count', 'veto'", "(reason IS NULL) = (choice = 'count')"),
    )
    op.drop_index("activation_closers", "activation")
    op.drop_column("activation", "closers")
