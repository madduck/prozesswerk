"""Wire models shared by the API and command-line client."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class LocalCredentials(BaseModel):
    """Local login request, excluded from diagnostic representations."""

    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")
    username: str = Field(min_length=1, max_length=255)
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

    reason: str = Field(min_length=1, max_length=1024, pattern=r"\S")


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
