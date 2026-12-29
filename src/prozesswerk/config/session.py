"""Engine session policy."""

from datetime import timedelta
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, SecretBytes


class SessionConfig(BaseModel):
    """Require a deployment signing key and default to one-week sessions."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True, extra="forbid")
    signing_key: SecretBytes = Field(min_length=32)
    session_ttl: timedelta = Field(default=timedelta(weeks=1), gt=timedelta(0))
    access_token_ttl: ClassVar[timedelta] = timedelta(minutes=5)
