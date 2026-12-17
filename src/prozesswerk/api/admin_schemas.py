"""Shared HTTP and CLI models for user and group administration."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ..auth.fields import StoredText

GroupName = Annotated[
    StoredText, Field(min_length=1, max_length=255, pattern=r"^[^/]*[^./\s][^/]*$")
]


class CreateGroup(BaseModel):
    """A group name usable as one URL segment."""

    model_config = ConfigDict(extra="forbid")
    name: GroupName


class GroupView(BaseModel):
    """A named group."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str


class UserView(BaseModel):
    """Account details without credentials or provider identifiers."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    display_name: str
    is_active: bool


class UserPage(BaseModel):
    """One page of accounts."""

    items: list[UserView]
    next_cursor: UUID | None


class GroupPage(BaseModel):
    """One page of groups."""

    items: list[GroupView]
    next_cursor: UUID | None


class MembershipResult(BaseModel):
    """Whether the request changed local membership."""

    changed: bool
