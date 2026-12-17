"""Local authentication policy."""

import re
from datetime import timedelta

from pydantic import BaseModel, Field, HttpUrl, PositiveInt, field_validator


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

    @field_validator("browser_origins")
    @classmethod
    def check_origins(cls, origins: frozenset[str]) -> frozenset[str]:
        """Require exact HTTPS origins in the form browsers send."""
        label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
        for origin in origins:
            if (
                not re.fullmatch(
                    rf"https://{label}(?:\.{label})*(?::[1-9][0-9]*)?", origin
                )
                or str(HttpUrl(origin)) != origin + "/"
            ):
                raise ValueError("invalid_browser_origin")
        return origins
