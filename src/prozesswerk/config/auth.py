"""Local authentication policy."""

import re
from collections.abc import Collection
from datetime import timedelta

from pydantic import BaseModel, Field, HttpUrl, PositiveInt, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PASSWORD_MAX_LENGTH = 4096

_LOCAL_HTTP = r"http://localhost(?::[1-9][0-9]*)?"


def trusted_origin(origin: str, allowed: Collection[str]) -> bool:
    """Match an exact listed origin; HTTP is allowed only for listed localhost."""
    return origin in allowed and (
        origin.startswith("https://") or re.fullmatch(_LOCAL_HTTP, origin) is not None
    )


class LoginLimits(BaseModel):
    """Independent failure limits within a deployment-defined interval."""

    per_username: PositiveInt
    per_ip: PositiveInt
    window: timedelta = Field(gt=timedelta(0))


class AuthConfig(BaseModel):
    """Keep local login disabled until explicitly enabled with a policy."""

    browser_origins: frozenset[str] = frozenset()
    websocket_origins: frozenset[str] = frozenset()
    local_enabled: bool = False
    limits: LoginLimits | None = None
    password_min_length: int = Field(default=12, ge=1, le=PASSWORD_MAX_LENGTH)

    @field_validator("browser_origins")
    @classmethod
    def check_origins(cls, origins: frozenset[str]) -> frozenset[str]:
        """Require exact HTTPS origins, or HTTP on localhost, as browsers send them."""
        label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
        for origin in origins:
            if (
                not re.fullmatch(
                    rf"https://{label}(?:\.{label})*(?::[1-9][0-9]*)?|{_LOCAL_HTTP}",
                    origin,
                )
                or str(HttpUrl(origin)) != origin + "/"
            ):
                raise ValueError("invalid_browser_origin")
        return origins


class AuthSettings(BaseSettings):
    """Read the local-account policy for commands that run without the server."""

    model_config = SettingsConfigDict(
        env_prefix="PROZESSWERK_", env_nested_delimiter="__", hide_input_in_errors=True
    )
    auth: AuthConfig = AuthConfig()
