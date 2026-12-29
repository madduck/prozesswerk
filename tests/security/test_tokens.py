"""Engine-only access tokens and the five-minute revocation bound."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
import pytest
from pydantic import SecretBytes, ValidationError

from prozesswerk.auth.tokens import Access, issue_access, verify_access
from prozesswerk.config.session import SessionConfig

NOW = datetime(2026, 12, 15, 11, 0, tzinfo=UTC)
USER = UUID(int=1)
SESSION = UUID(int=2)
KEY = b"unit-test-only-" * 5
CONFIG = SessionConfig(signing_key=SecretBytes(KEY), session_ttl=timedelta(days=1))


def test_t09_access_boundary() -> None:
    token = issue_access(CONFIG, USER, SESSION, at=NOW)
    expiry = NOW + timedelta(minutes=5)
    assert verify_access(
        CONFIG, token, at=expiry - timedelta(microseconds=1)
    ) == Access(USER, SESSION, expiry)
    assert verify_access(CONFIG, token, at=expiry) is None
    assert verify_access(CONFIG, token, at=NOW - timedelta(seconds=1)) is None
    claims = jwt.decode(
        token,
        KEY,
        algorithms=["HS256"],
        audience="prozesswerk",
        options={"verify_exp": False, "verify_iat": False},
    )
    assert set(claims) == {"sub", "sid", "aud", "iat", "exp"}


@pytest.mark.parametrize(
    ("algorithm", "key"),
    [
        ("none", None),
        ("HS384", KEY),
        ("HS512", KEY),
        ("HS256", b"unrelated-test-key-" * 4),
    ],
)
def test_reject_other_algorithms_and_keys(algorithm: str, key: bytes | None) -> None:
    claims = {
        "sub": str(USER),
        "sid": str(SESSION),
        "aud": "prozesswerk",
        "iat": int(NOW.timestamp()),
        "exp": int(NOW.timestamp()) + 300,
    }
    token = jwt.encode(claims, key, algorithm=algorithm)
    assert verify_access(CONFIG, token, at=NOW) is None


@pytest.mark.parametrize(
    "bad",
    [
        {"aud": "example.org"},
        {"sid": "wrong"},
        {"sub": "wrong"},
        {"sid": None},
        {"sid": 12345678901234567890123456789012},
        {"nbf": 0},
        {"exp": "later"},
        {"iat": "now"},
        {"exp": int(NOW.timestamp()) + 301},
        {"exp": None},
    ],
)
def test_reject_invalid_claims(bad: dict[str, object]) -> None:
    claims = {
        "sub": str(USER),
        "sid": str(SESSION),
        "aud": "prozesswerk",
        "iat": int(NOW.timestamp()),
        "exp": int(NOW.timestamp()) + 300,
    }
    token = jwt.encode(claims | bad, KEY, algorithm="HS256")
    assert verify_access(CONFIG, token, at=NOW) is None


def test_session_lifetime_defaults_to_one_week() -> None:
    assert SessionConfig(signing_key=SecretBytes(KEY)).session_ttl == timedelta(weeks=1)


def test_reject_short_signing_key() -> None:
    with pytest.raises(ValidationError):
        SessionConfig(signing_key=SecretBytes(b"short"), session_ttl=timedelta(hours=1))
