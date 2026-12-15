"""Local authentication policy."""

from datetime import timedelta

from pydantic import BaseModel, Field, PositiveInt


class LoginLimits(BaseModel):
    """Independent failure limits within a deployment-defined interval."""

    per_username: PositiveInt
    per_ip: PositiveInt
    window: timedelta = Field(gt=timedelta(0))


class AuthConfig(BaseModel):
    """Keep local login disabled until explicitly enabled with a policy."""

    websocket_origins: frozenset[str] = frozenset()
    local_enabled: bool = False
    limits: LoginLimits | None = None
