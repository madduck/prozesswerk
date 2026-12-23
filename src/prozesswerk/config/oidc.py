"""Identity provider settings."""

from typing import Annotated
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
)

from .dev import allow_http_localhost


def _validate_url(value: str, *, allow_http_localhost: bool = False) -> str:
    parts = urlsplit(value)
    if (
        not (
            parts.scheme == "https"
            or (
                allow_http_localhost
                and parts.scheme == "http"
                and parts.hostname == "localhost"
            )
        )
        or not parts.hostname
        or parts.username is not None
        or parts.netloc.endswith(":")
        or parts.port == 0
        or "#" in value
        or "\\" in value
        or any(c.isspace() or not c.isprintable() for c in value)
    ):
        raise ValueError("invalid_oidc_url")
    return value


Endpoint = Annotated[str, AfterValidator(_validate_url)]


def checked_callback(value: str) -> str:
    """Check a callback that the browser sent with a login request (ADR-0104)."""
    return _validate_url(value, allow_http_localhost=allow_http_localhost())


class ProviderConfig(BaseModel):
    """Identify the engine to the identity provider and name its endpoints."""

    model_config = ConfigDict(hide_input_in_errors=True)
    issuer: Endpoint = Field(pattern=r"^[^?]+$")
    client_id: str = Field(min_length=1)
    client_secret: SecretStr = Field(min_length=1)
    scope: str = "openid profile email offline_access"


class OIDCConfig(BaseModel):
    """Select the membership claim and opt in to provider-created groups."""

    groups_claim: str = "groups"
    autocreate_groups: bool = False
