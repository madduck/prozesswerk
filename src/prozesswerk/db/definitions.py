"""Immutable process versions and their deployed bundle records."""

from datetime import datetime
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY
from sqlmodel import Field, SQLModel

from .runs import RUN_EVENT_TYPES, STEP_EVENT_TYPES


class Definition(SQLModel, table=True):
    """One deployed version of a named process."""

    __table_args__ = (
        sa.UniqueConstraint("name", "version"),
        sa.CheckConstraint("version >= 1", name="definition_positive_version"),
    )
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    name: str = Field(sa_type=sa.Text)
    version: int
    bundle_hash: str = Field(sa_type=sa.Text)
    deployed_by: UUID = Field(foreign_key="user.id")
    deployed_at: datetime = Field(sa_type=sa.DateTime(timezone=True))


class ArchivedProcess(SQLModel, table=True):
    """The name of a process hidden from the catalogue, in all versions (ADR-0128)."""

    __tablename__ = "archived_process"
    name: str = Field(sa_type=sa.Text, primary_key=True)


class DefinitionParticipant(SQLModel, table=True):
    """A participant bound to a user or group ID at deployment.

    A people list has no ref; its users are in `DefinitionMember` (ADR-0115).
    """

    __tablename__ = "definition_participant"
    __table_args__ = (
        sa.CheckConstraint(
            "(kind = 'people') = (ref IS NULL)", name="definition_participant_ref"
        ),
    )
    definition_id: UUID = Field(foreign_key="definition.id", primary_key=True)
    name: str = Field(sa_type=sa.Text, primary_key=True)
    kind: str = Field(
        sa_type=sa.Enum(
            "person",
            "group",
            "people",
            native_enum=False,
            create_constraint=True,
            name="definition_participant_kind",
        )
    )
    ref: UUID | None = None
    # Its people get a step only if it is handed to them (ADR-0131).
    on_escalation: bool = Field(
        default=False, sa_column_kwargs={"server_default": sa.false()}
    )


class DefinitionMember(SQLModel, table=True):
    """A user named by a people list, bound at deployment (ADR-0115)."""

    __tablename__ = "definition_member"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["definition_id", "name"],
            ["definition_participant.definition_id", "definition_participant.name"],
        ),
    )
    definition_id: UUID = Field(primary_key=True)
    name: str = Field(sa_type=sa.Text, primary_key=True)
    user_id: UUID = Field(foreign_key="user.id", primary_key=True)


class DefinitionStartRule(SQLModel, table=True):
    """A named starter or permission for any authenticated user."""

    __tablename__ = "definition_start_rule"
    __table_args__ = (
        sa.UniqueConstraint(
            "definition_id", "kind", "ref", postgresql_nulls_not_distinct=True
        ),
        sa.CheckConstraint(
            "(kind = 'any_authenticated') = (ref IS NULL)",
            name="definition_start_rule_ref",
        ),
    )
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    definition_id: UUID = Field(foreign_key="definition.id")
    kind: str = Field(
        sa_type=sa.Enum(
            "group",
            "person",
            "people",
            "any_authenticated",
            native_enum=False,
            create_constraint=True,
            name="definition_start_rule_kind",
        )
    )
    ref: str | None = Field(default=None, sa_type=sa.Text)


class DefinitionAsset(SQLModel, table=True):
    """One bundle file, including BPMN, templates and binary assets."""

    __tablename__ = "definition_file"
    definition_id: UUID = Field(foreign_key="definition.id", primary_key=True)
    path: str = Field(sa_type=sa.Text, primary_key=True)
    sha256: str = Field(sa_type=sa.Text)
    content: bytes


class DeploymentReceipt(SQLModel, table=True):
    """The version returned for a deployment key."""

    __tablename__ = "deployment_receipt"
    actor_id: UUID = Field(foreign_key="user.id", primary_key=True)
    key: UUID = Field(primary_key=True)
    definition_id: UUID = Field(foreign_key="definition.id")
    expires_at: datetime = Field(sa_type=sa.DateTime(timezone=True))


# A run event type, or a step event type and a step ID (ADR-0112).
_ENTRY = rf"({'|'.join(RUN_EVENT_TYPES)}|({'|'.join(STEP_EVENT_TYPES)})::\S+)"


class DefinitionDeclaredWebhook(SQLModel, table=True):
    """A named webhook a version declares, and the run events it receives (ADR-0093).

    An entry such as `StepCompleted::draft` receives the event for one step only.
    """

    __tablename__ = "definition_declared_webhook"
    __table_args__ = (
        sa.CheckConstraint(
            "name ~ '^[a-z][a-z0-9-]{0,62}$'", name="definition_declared_webhook_name"
        ),
        sa.CheckConstraint(
            "array_position(event_types, NULL) IS NULL "
            f"AND array_to_string(event_types, ' ') ~ '^{_ENTRY}( {_ENTRY})*$'",
            name="definition_declared_webhook_events",
        ),
    )
    definition_id: UUID = Field(foreign_key="definition.id", primary_key=True)
    name: str = Field(sa_type=sa.Text, primary_key=True)
    event_types: list[str] = Field(sa_type=ARRAY(sa.Text))
