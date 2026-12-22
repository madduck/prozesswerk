"""Store local sessions, detect credential reuse and audit revocations."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    """Add session state without changing the existing audit history."""
    op.create_table(
        "session",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False, index=True
        ),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("refresh_hash", sa.LargeBinary(), unique=True, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "spent_refresh",
        sa.Column("digest", sa.LargeBinary(), primary_key=True),
        sa.Column(
            "session_id",
            sa.Uuid(),
            sa.ForeignKey("session.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE (refresh_hash, revoked_at) ON session TO prozesswerk_app"
    )
    op.execute("GRANT SELECT, INSERT ON spent_refresh TO prozesswerk_app")
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type",
        "system_event",
        "type IN ('AdminBootstrapped', 'SessionRevoked')",
    )


def downgrade() -> None:
    """Refuse to discard sessions and revocation events."""
    op.execute("LOCK TABLE session, spent_refresh IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM session) OR EXISTS (SELECT FROM spent_refresh) THEN
                RAISE EXCEPTION 'Cannot drop stored sessions';
            END IF;
        END $$
    """)
    op.drop_constraint("system_event_type", "system_event", type_="check")
    op.create_check_constraint(
        "system_event_type", "system_event", "type = 'AdminBootstrapped'"
    )
    op.drop_table("spent_refresh")
    op.drop_table("session")
