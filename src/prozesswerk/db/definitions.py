"""Immutable process versions and their deployed bundle records."""

from datetime import datetime
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlmodel import Field, SQLModel


class Definition(SQLModel, table=True):
    """One deployed version of a named process."""

    __table_args__ = (
        sa.UniqueConstraint("name", "version"),
        sa.CheckConstraint("version >= 1", name="definition_positive_version"),
    )
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    name: str = Field(sa_type=sa.Text)
    version: int
    bundle_hash: str = Field(sa_type=sa.Text, unique=True)
    deployed_by: UUID = Field(foreign_key="user.id")
    deployed_at: datetime = Field(sa_type=sa.DateTime(timezone=True))


class DefinitionParticipant(SQLModel, table=True):
    """A participant bound to a user or group ID at deployment."""

    __tablename__ = "definition_participant"
    definition_id: UUID = Field(foreign_key="definition.id", primary_key=True)
    name: str = Field(sa_type=sa.Text, primary_key=True)
    kind: str = Field(
        sa_type=sa.Enum(
            "person",
            "group",
            native_enum=False,
            create_constraint=True,
            name="definition_participant_kind",
        )
    )
    ref: UUID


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
    """The version returned for a designer’s deployment key."""

    __tablename__ = "deployment_receipt"
    actor_id: UUID = Field(foreign_key="user.id", primary_key=True)
    key: UUID = Field(primary_key=True)
    definition_id: UUID = Field(foreign_key="definition.id")
    expires_at: datetime = Field(sa_type=sa.DateTime(timezone=True))
