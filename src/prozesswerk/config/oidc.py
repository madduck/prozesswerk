"""Identity provider settings."""

from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr


def _https(value: str) -> str:
    parts = urlsplit(value)
    if (
        parts.scheme != "https"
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


Endpoint = Annotated[str, AfterValidator(_https)]


class ProviderConfig(BaseModel):
    """Use deployment settings, not the incoming Host header, for redirects."""

    model_config = ConfigDict(hide_input_in_errors=True)
    issuer: Endpoint = Field(pattern=r"^[^?]+$")
    client_id: str = Field(min_length=1)
    client_secret: SecretStr = Field(min_length=1)
    callback: Endpoint
    scope: str = "openid profile email offline_access"


class OIDCConfig(BaseModel):
    """Select the membership claim and opt in to provider-created groups."""

    groups_claim: str = "groups"
    autocreate_groups: bool = False
