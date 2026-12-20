"""Rename declared slots to participants (ADR-0080)."""

from alembic import op

revision = "0020"
down_revision = "0019"


def upgrade() -> None:
    """Rename the declaration table, its enum constraint and the activation column."""
    op.rename_table("definition_actor", "definition_participant")
    op.execute(
        "ALTER TABLE definition_participant "
        "RENAME CONSTRAINT definition_actor_kind TO definition_participant_kind"
    )
    op.alter_column("activation", "actor_slot", new_column_name="participant")
    op.drop_constraint("activation_kind_source", "activation", type_="check")
    op.execute(
        "UPDATE activation SET actor_source = 'participant' WHERE actor_source = 'slot'"
    )
    op.create_check_constraint(
        "activation_kind_source",
        "activation",
        "kind = 'user_task' AND actor_source = 'participant'",
    )


def downgrade() -> None:
    """Restore the slot names, which are used by stored activations."""
    op.drop_constraint("activation_kind_source", "activation", type_="check")
    op.execute(
        "UPDATE activation SET actor_source = 'slot' WHERE actor_source = 'participant'"
    )
    op.create_check_constraint(
        "activation_kind_source",
        "activation",
        "kind = 'user_task' AND actor_source = 'slot'",
    )
    op.alter_column("activation", "participant", new_column_name="actor_slot")
    op.execute(
        "ALTER TABLE definition_participant "
        "RENAME CONSTRAINT definition_participant_kind TO definition_actor_kind"
    )
    op.rename_table("definition_participant", "definition_actor")
