"""Identity provider settings."""

from typing import Annotated, Self
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    model_validator,
)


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


class ProviderConfig(BaseModel):
    """Use deployment settings, not the incoming Host header, for redirects."""

    model_config = ConfigDict(hide_input_in_errors=True)
    issuer: Endpoint = Field(pattern=r"^[^?]+$")
    client_id: str = Field(min_length=1)
    client_secret: SecretStr = Field(min_length=1)
    callback: str
    scope: str = "openid profile email offline_access"
    dev_allow_http_localhost: bool = False

    @model_validator(mode="after")
    def validate_callback(self) -> Self:
        """Require HTTPS for the callback unless localhost HTTP is enabled for development."""
        _validate_url(self.callback, allow_http_localhost=self.dev_allow_http_localhost)
        return self


class OIDCConfig(BaseModel):
    """Select the membership claim and opt in to provider-created groups."""

    groups_claim: str = "groups"
    autocreate_groups: bool = False
