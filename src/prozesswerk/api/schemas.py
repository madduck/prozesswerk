"""Wire models shared by the API and command-line client."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from ..auth.fields import StoredText
from ..config.oidc import Endpoint

StartKind = Literal["any_authenticated", "group", "person"]


class DefinitionView(BaseModel):
    """One immutable version, its start rule and declared actor kinds."""

    id: UUID
    name: str
    version: int
    bundle_hash: str
    start_kind: StartKind
    start_ref: str | None
    actors: dict[str, str]


class DefinitionPage(BaseModel):
    """A page of deployed versions, newest first."""

    items: list[DefinitionView]
    next_cursor: UUID | None


class AuditEntry(BaseModel):
    """One privileged action outside a process run."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    type: str
    actor: str
    occurred_at: AwareDatetime
    payload: dict[str, object]
    schema_version: int

    @field_validator("occurred_at")
    @classmethod
    def as_utc(cls, value: datetime) -> datetime:
        """Keep the wire time independent of the database session time zone."""
        return value.astimezone(UTC)


class SystemEvents(BaseModel):
    """A page of privileged actions and the cursor for the next page."""

    items: list[AuditEntry]
    next_cursor: UUID | None


class DevicePoll(BaseModel):
    """An engine-only handle, not the upstream device code."""

    ticket: str = Field(min_length=43, max_length=43, repr=False)


class Pending(BaseModel):
    """Seconds to wait before the next request."""

    interval: int = Field(gt=0)


class DeviceStart(DevicePoll, Pending):
    """Instructions to display and the private polling ticket."""

    verification_uri: Endpoint
    user_code: str = Field(pattern=r"^[ -~]+$", max_length=128)
    expires_in: int = Field(gt=0)


class LocalCredentials(BaseModel):
    """Local login request, excluded from diagnostic representations."""

    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")
    username: StoredText = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=4096, repr=False)


class RefreshRequest(BaseModel):
    """Present only an engine refresh token."""

    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")
    refresh_token: str = Field(min_length=1, max_length=256, repr=False)


class TokenPair(RefreshRequest):
    """Credentials issued together after a successful transaction."""

    access_token: str = Field(repr=False)


class RevokeRequest(BaseModel):
    """Administrator-supplied reason for ending a user’s sessions."""

    reason: StoredText = Field(min_length=1, max_length=1024, pattern=r"\S")


class RevokeResult(BaseModel):
    """Number of sessions closed by the original request."""

    revoked: int


class CurrentUser(BaseModel):
    """Current account and effective database grants."""

    id: UUID
    display_name: str
    email: str | None
    groups: list[str]
    is_admin: bool
