"""Identity records and independently managed group memberships."""

from enum import StrEnum
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


class User(SQLModel, table=True):
    """A person whose email and name can change independently of login."""

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    display_name: str
    email: str | None = None
    is_active: bool = True
    locale: str | None = None


class UserPreferences(SQLModel, table=True):
    """Settings one interface keeps for one person, opaque to the engine."""

    __tablename__ = "user_preferences"
    user_id: UUID = Field(foreign_key="user.id", primary_key=True)
    client: str = Field(primary_key=True)
    data: dict[str, object] = Field(sa_type=JSONB)


class Identity(SQLModel, table=True):
    """A login name scoped to its provider."""

    provider: str = Field(primary_key=True)
    subject: str = Field(primary_key=True)
    user_id: UUID = Field(foreign_key="user.id")


class LocalCredential(SQLModel, table=True):
    """Password material kept out of user queries and serialisation."""

    __tablename__ = "local_credential"
    user_id: UUID = Field(foreign_key="user.id", primary_key=True)
    password_hash: str = Field(repr=False, exclude=True)


class Group(SQLModel, table=True):
    """A named group that grants access through membership."""

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    name: str = Field(unique=True)


class Source(StrEnum):
    """Authority that manages a membership."""

    local = "local"
    oidc = "oidc"


class GroupMembership(SQLModel, table=True):
    """The same grant can exist independently under both authorities."""

    __tablename__ = "group_membership"
    user_id: UUID = Field(foreign_key="user.id", primary_key=True)
    group_id: UUID = Field(foreign_key="group.id", primary_key=True)
    source: Source = Field(
        primary_key=True,
        sa_type=sa.Enum(
            Source, native_enum=False, create_constraint=True, name="membership_source"
        ),
    )
