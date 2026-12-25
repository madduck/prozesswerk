"""Name several chosen people as one participant (ADR-0115)."""

import sqlalchemy as sa
from alembic import op

revision = "0039"
down_revision = "0038"

_PARTICIPANT_KINDS = ("person", "group")
_START_KINDS = ("group", "person", "any_authenticated")


def _kinds(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    """Add people lists, their member table, and the kinds that name them."""
    op.drop_constraint(
        "definition_participant_kind", "definition_participant", type_="check"
    )
    op.create_check_constraint(
        "definition_participant_kind",
        "definition_participant",
        f"kind IN ({_kinds((*_PARTICIPANT_KINDS, 'people'))})",
    )
    op.alter_column("definition_participant", "ref", nullable=True)
    op.create_check_constraint(
        "definition_participant_ref",
        "definition_participant",
        "(kind = 'people') = (ref IS NULL)",
    )
    op.drop_constraint(
        "definition_start_rule_kind", "definition_start_rule", type_="check"
    )
    op.create_check_constraint(
        "definition_start_rule_kind",
        "definition_start_rule",
        f"kind IN ({_kinds((*_START_KINDS, 'people'))})",
    )
    op.create_table(
        "definition_member",
        sa.Column("definition_id", sa.Uuid, primary_key=True),
        sa.Column("name", sa.Text, primary_key=True),
        sa.Column("user_id", sa.Uuid, sa.ForeignKey("user.id"), primary_key=True),
        sa.ForeignKeyConstraint(
            ["definition_id", "name"],
            ["definition_participant.definition_id", "definition_participant.name"],
        ),
    )
    op.execute("GRANT SELECT, INSERT ON definition_member TO prozesswerk_app")


def downgrade() -> None:
    """Refuse to discard people lists, which the old kinds cannot hold."""
    op.execute(
        "LOCK TABLE definition_member, definition_participant, definition_start_rule "
        "IN ACCESS EXCLUSIVE MODE"
    )
    op.execute(
        """
        DO $$ BEGIN
            IF EXISTS (SELECT FROM definition_member)
                OR EXISTS (SELECT FROM definition_participant WHERE kind = 'people')
                OR EXISTS (SELECT FROM definition_start_rule WHERE kind = 'people') THEN
                RAISE EXCEPTION 'Cannot drop people lists';
            END IF;
        END $$
        """
    )
    op.drop_table("definition_member")
    op.drop_constraint(
        "definition_start_rule_kind", "definition_start_rule", type_="check"
    )
    op.create_check_constraint(
        "definition_start_rule_kind",
        "definition_start_rule",
        f"kind IN ({_kinds(_START_KINDS)})",
    )
    op.drop_constraint(
        "definition_participant_ref", "definition_participant", type_="check"
    )
    op.alter_column("definition_participant", "ref", nullable=False)
    op.drop_constraint(
        "definition_participant_kind", "definition_participant", type_="check"
    )
    op.create_check_constraint(
        "definition_participant_kind",
        "definition_participant",
        f"kind IN ({_kinds(_PARTICIPANT_KINDS)})",
    )
