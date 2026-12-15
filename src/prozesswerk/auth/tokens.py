"""Engine access tokens. Identity provider tokens never enter this path."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import jwt

from ..config.session import SessionConfig

AUDIENCE = "prozesswerk"


@dataclass(frozen=True)
class Access:
    """Signed identity only. Resolve permissions from the database."""

    user_id: UUID
    session_id: UUID
    expires_at: datetime


def issue_access(
    config: SessionConfig, user_id: UUID, session_id: UUID, *, at: datetime
) -> str:
    """Sign a short-lived access token at the supplied instant."""
    return jwt.encode(
        {
            "sub": str(user_id),
            "sid": str(session_id),
            "aud": AUDIENCE,
            "iat": at,
            "exp": at + config.access_token_ttl,
        },
        config.signing_key.get_secret_value(),
        algorithm="HS256",
    )


def verify_access(config: SessionConfig, token: str, *, at: datetime) -> Access | None:
    """Verify signature, audience and lifetime without looking up the session."""
    try:
        claims = jwt.decode(
            token,
            config.signing_key.get_secret_value(),
            algorithms=["HS256"],
            audience=AUDIENCE,
            options={
                "require": ["sub", "sid", "aud", "iat", "exp"],
                "strict_aud": True,
                # Check time against the injected clock below, not PyJWT’s wall clock.
                "verify_exp": False,
                "verify_iat": False,
                "verify_nbf": False,
            },
        )
        start, end = claims["iat"], claims["exp"]
        if (
            set(claims) != {"sub", "sid", "aud", "iat", "exp"}
            or not isinstance(claims["sid"], str)
            or type(start) is not int
            or type(end) is not int
        ):
            return None
        if (
            not start <= at.timestamp() < end
            or end - start > config.access_token_ttl.total_seconds()
        ):
            return None
        return Access(
            UUID(claims["sub"]),
            UUID(claims["sid"]),
            datetime.fromtimestamp(end, UTC),
        )
    except (jwt.InvalidTokenError, ValueError):
        return None
