"""Shared HTTP and CLI models for user and group administration."""

import unicodedata
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from ..auth.fields import StoredText
from ..config.auth import PASSWORD_MAX_LENGTH
from ..db.identity import Source

GroupName = Annotated[
    StoredText, Field(min_length=1, max_length=255, pattern=r"^[^/]*[^./\s][^/]*$")
]


def _no_control_or_format(value: str) -> str:
    if any(unicodedata.category(char) in {"Cc", "Cf"} for char in value):
        raise ValueError("control_or_format_character")
    return value


DisplayName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
    AfterValidator(_no_control_or_format),
]


class CreateGroup(BaseModel):
    """A group name usable as one URL segment."""

    model_config = ConfigDict(extra="forbid")
    name: GroupName


class MembershipRef(BaseModel):
    """A group that a user belongs to, and the authority that granted it."""

    group_id: UUID
    name: str
    source: Source


class MemberRef(BaseModel):
    """A user in a group, and the authority that granted the membership."""

    user_id: UUID
    display_name: str
    is_active: bool
    source: Source


class GroupView(BaseModel):
    """A named group and its members."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    members: list[MemberRef] = []


class UserView(BaseModel):
    """Account details and groups, without credentials or provider identifiers."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    display_name: str
    is_active: bool
    groups: list[MembershipRef] = []


class UserEntry(UserView):
    """An account in the admin list, and whether it has a local login."""

    local_login: bool


class UserPage(BaseModel):
    """One page of accounts."""

    items: list[UserEntry]
    next_cursor: UUID | None


class GroupPage(BaseModel):
    """One page of groups."""

    items: list[GroupView]
    next_cursor: UUID | None


class DeactivateRequest(BaseModel):
    """Administrator-supplied reason for deactivating an account."""

    reason: StoredText = Field(min_length=1, max_length=1024, pattern=r"\S")


class DisplayNameChange(BaseModel):
    """A new display name, trimmed before it is checked and stored."""

    model_config = ConfigDict(extra="forbid")
    display_name: DisplayName


class PasswordChange(BaseModel):
    """A new local password, and the current one when changing your own."""

    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")
    password: str = Field(max_length=PASSWORD_MAX_LENGTH, repr=False)
    current_password: str | None = Field(
        default=None, min_length=1, max_length=PASSWORD_MAX_LENGTH, repr=False
    )


class MembershipResult(BaseModel):
    """Whether the request changed the account or its local membership."""

    changed: bool
