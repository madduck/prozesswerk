"""Store kickoff data at run start and link it from the run."""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"


def upgrade() -> None:
    """Allow kickoff records and let the start command set their reference."""
    op.drop_constraint("data_record_kind", "data_record", type_="check")
    op.create_check_constraint(
        "data_record_kind",
        "data_record",
        "kind IN ('form_submission', 'kickoff')",
    )
    op.add_column(
        "run",
        sa.Column("kickoff_ref", sa.Uuid, sa.ForeignKey("data_record.id")),
    )
    op.execute("GRANT UPDATE (kickoff_ref) ON run TO prozesswerk_app")


def downgrade() -> None:
    """Refuse to discard stored kickoff data."""
    op.execute("LOCK TABLE data_record IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM data_record WHERE kind = 'kickoff') THEN
                RAISE EXCEPTION 'Cannot drop stored kickoff data';
            END IF;
        END $$
    """)
    op.execute("REVOKE UPDATE (kickoff_ref) ON run FROM prozesswerk_app")
    op.drop_column("run", "kickoff_ref")
    op.drop_constraint("data_record_kind", "data_record", type_="check")
    op.create_check_constraint(
        "data_record_kind",
        "data_record",
        "kind = 'form_submission'",
    )
