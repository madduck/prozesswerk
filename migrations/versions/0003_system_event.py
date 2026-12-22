"""Create the system log and grant runtime access without table ownership."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    """Grant the application only the operations required for each table."""
    op.create_table(
        "system_event",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "type",
            sa.Enum(
                "AdminBootstrapped",
                name="system_event_type",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
    )
    op.execute("REVOKE ALL ON system_event FROM PUBLIC, prozesswerk_app")
    op.execute(
        'GRANT SELECT, INSERT ON system_event, identity, "group" TO prozesswerk_app'
    )
    op.execute(
        'GRANT SELECT, INSERT, UPDATE ON "user", local_credential TO prozesswerk_app'
    )
    op.execute("GRANT SELECT, INSERT, DELETE ON group_membership TO prozesswerk_app")


def downgrade() -> None:
    """Refuse to discard the system log, then remove runtime grants."""
    op.execute("LOCK TABLE system_event IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM system_event) THEN
                RAISE EXCEPTION 'Cannot drop stored system events';
            END IF;
        END $$
    """)
    op.execute("REVOKE SELECT, INSERT, DELETE ON group_membership FROM prozesswerk_app")
    op.execute(
        'REVOKE SELECT, INSERT, UPDATE ON "user", local_credential FROM prozesswerk_app'
    )
    op.execute('REVOKE SELECT, INSERT ON identity, "group" FROM prozesswerk_app')
    op.drop_table("system_event")
