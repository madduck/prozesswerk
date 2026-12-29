"""Local authentication policy."""

import re
from collections.abc import Collection
from datetime import timedelta

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, PositiveInt, field_validator

from .dev import allow_http_localhost

PASSWORD_MAX_LENGTH = 4096

_LOCAL_HTTP = r"http://localhost(?::[1-9][0-9]*)?"


def trusted_origin(origin: str, allowed: Collection[str]) -> bool:
    """Match an exact listed origin; HTTP only for listed localhost in development."""
    return origin in allowed and (
        origin.startswith("https://")
        or (allow_http_localhost() and re.fullmatch(_LOCAL_HTTP, origin) is not None)
    )


def _checked_origin(origin: str) -> str:
    """Require an exact HTTPS origin, or HTTP on localhost in development."""
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    pattern = rf"https://{label}(?:\.{label})*(?::[1-9][0-9]*)?"
    if allow_http_localhost():
        pattern += f"|{_LOCAL_HTTP}"
    if not re.fullmatch(pattern, origin) or str(HttpUrl(origin)) != origin + "/":
        raise ValueError("invalid_browser_origin")
    return origin


class LoginLimits(BaseModel):
    """Independent failure limits within one interval."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    per_username: PositiveInt = 5
    per_ip: PositiveInt = 30
    window: timedelta = Field(default=timedelta(minutes=5), gt=timedelta(0))


class AuthConfig(BaseModel):
    """Keep local login disabled until explicitly enabled."""

    browser_origins: frozenset[str] = frozenset()
    # The engine's own public origin. It may open sockets and needs no CORS.
    origin: str | None = None
    local_enabled: bool = False
    limits: LoginLimits = LoginLimits()
    password_min_length: int = Field(default=12, ge=1, le=PASSWORD_MAX_LENGTH)

    @field_validator("browser_origins")
    @classmethod
    def check_browser_origins(cls, origins: frozenset[str]) -> frozenset[str]:
        """Require exact origins."""
        return frozenset(_checked_origin(origin) for origin in origins)

    @field_validator("origin")
    @classmethod
    def check_origin(cls, origin: str | None) -> str | None:
        """Require an exact origin."""
        return None if origin is None else _checked_origin(origin)
