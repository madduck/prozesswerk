"""Store immutable process versions, actor bindings, start rules and files."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"


def upgrade() -> None:
    """Allow the runtime to insert and read deployed definitions."""
    op.create_table(
        "definition",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("bundle_hash", sa.Text, nullable=False, unique=True),
        sa.Column("deployed_by", sa.Uuid, sa.ForeignKey("user.id"), nullable=False),
        sa.Column("deployed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("name", "version"),
        sa.CheckConstraint("version >= 1", name="definition_positive_version"),
    )
    op.create_table(
        "definition_actor",
        sa.Column(
            "definition_id", sa.Uuid, sa.ForeignKey("definition.id"), primary_key=True
        ),
        sa.Column("name", sa.Text, primary_key=True),
        sa.Column(
            "kind",
            sa.Enum(
                "person",
                "group",
                native_enum=False,
                create_constraint=True,
                name="definition_actor_kind",
            ),
            nullable=False,
        ),
        sa.Column("ref", sa.Uuid, nullable=False),
    )
    op.create_table(
        "definition_start_rule",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column(
            "definition_id", sa.Uuid, sa.ForeignKey("definition.id"), nullable=False
        ),
        sa.Column(
            "kind",
            sa.Enum(
                "group",
                "person",
                "any_authenticated",
                native_enum=False,
                create_constraint=True,
                name="definition_start_rule_kind",
            ),
            nullable=False,
        ),
        sa.Column("ref", sa.Text),
        sa.UniqueConstraint(
            "definition_id", "kind", "ref", postgresql_nulls_not_distinct=True
        ),
        sa.CheckConstraint(
            "(kind = 'any_authenticated') = (ref IS NULL)",
            name="definition_start_rule_ref",
        ),
    )
    op.create_table(
        "definition_file",
        sa.Column(
            "definition_id", sa.Uuid, sa.ForeignKey("definition.id"), primary_key=True
        ),
        sa.Column("path", sa.Text, primary_key=True),
        sa.Column("sha256", sa.Text, nullable=False),
        sa.Column("content", sa.LargeBinary, nullable=False),
    )
    op.execute(
        "GRANT SELECT, INSERT ON definition, definition_actor, definition_start_rule, definition_file TO prozesswerk_app"
    )


def downgrade() -> None:
    """Refuse to discard deployed definitions, then remove their bundle records."""
    op.execute("LOCK TABLE definition IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM definition) THEN
                RAISE EXCEPTION 'Cannot drop stored definitions';
            END IF;
        END $$
    """)
    op.drop_table("definition_file")
    op.drop_table("definition_start_rule")
    op.drop_table("definition_actor")
    op.drop_table("definition")
