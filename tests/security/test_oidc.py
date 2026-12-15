"""Validate provider assertions against generated keys without network access."""

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from unittest.mock import patch

import httpx2
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import Engine

from prozesswerk.api import create_app
from prozesswerk.auth.oidc import IDTokens
from tests.integration.test_api import AUTH, SESSIONS, URL

NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)
ISSUER = "https://id.example.org"
CLIENT = "process-client"
CLAIMS = {
    "iss": ISSUER,
    "sub": "employee-7",
    "aud": CLIENT,
    "iat": int(NOW.timestamp()),
    "exp": int(NOW.timestamp()) + 120,
    "nonce": "login-nonce",
}


@pytest.fixture(scope="module")
def private_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def verifier(private_key: rsa.RSAPrivateKey) -> Iterator[IDTokens]:
    public = jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
    with patch.object(
        jwt.PyJWKClient,
        "fetch_data",
        return_value={
            "keys": [{**public, "kid": "test", "alg": "RS256", "use": "sig"}]
        },
    ):
        yield IDTokens(ISSUER, CLIENT, jwt.PyJWKClient(ISSUER + "/jwks"))


def _sign(key: rsa.RSAPrivateKey, claims: dict[str, object], kid: str = "test") -> str:
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


def test_login_and_refresh(verifier: IDTokens, private_key: rsa.RSAPrivateKey) -> None:
    token = _sign(private_key, CLAIMS)
    assert verifier.login(token, nonce="login-nonce", at=NOW) == CLAIMS
    claims = {k: v for k, v in CLAIMS.items() if k != "nonce"}
    assert (
        verifier.refresh(_sign(private_key, claims), subject="employee-7", at=NOW)
        == claims
    )
    with pytest.raises(jwt.InvalidTokenError):
        verifier.refresh(token, subject="someone-else", at=NOW)
    with pytest.raises(jwt.InvalidTokenError):
        verifier.login(_sign(private_key, claims), nonce="expected", at=NOW)


@pytest.mark.parametrize(
    "change",
    [
        {"iss": "https://other.example.org"},
        {"aud": "other"},
        {"aud": [CLIENT, "other"]},
        {"azp": "other"},
        {"nonce": "different"},
        {"nonce": 17},
        {"sub": ""},
        {"iat": int(NOW.timestamp()) + 1},
        {"exp": int(NOW.timestamp())},
        {"nbf": int(NOW.timestamp()) + 1},
        {"exp": "tomorrow"},
        {"iat": True},
        {"nbf": "bad"},
        {"exp": None},
    ],
)
def test_invalid_claims(
    verifier: IDTokens, private_key: rsa.RSAPrivateKey, change: dict[str, object]
) -> None:
    with pytest.raises(jwt.InvalidTokenError):
        verifier.login(
            _sign(private_key, {**CLAIMS, **change}), nonce="login-nonce", at=NOW
        )


def test_reject_untrusted_signatures(
    verifier: IDTokens, private_key: rsa.RSAPrivateKey
) -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    for token in (
        _sign(other, CLAIMS),
        _sign(private_key, CLAIMS, "unknown"),
        jwt.encode(CLAIMS, private_key, algorithm="RS256"),
        jwt.encode(CLAIMS, None, algorithm="none"),
        jwt.encode(CLAIMS, b"x" * 32, algorithm="HS256", headers={"kid": "test"}),
    ):
        with pytest.raises(jwt.PyJWTError):
            verifier.login(token, nonce="login-nonce", at=NOW)


def test_provider_token_is_not_an_api_credential(
    postgres: Engine, private_key: rsa.RSAPrivateKey
) -> None:
    app = create_app(postgres, AUTH, SESSIONS, clock=lambda: NOW)

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=URL
        ) as client:
            with patch.object(jwt.PyJWKClient, "fetch_data") as fetch:
                response = await client.get(
                    "me",
                    headers={"Authorization": "Bearer " + _sign(private_key, CLAIMS)},
                )
                assert response.status_code == 401
                fetch.assert_not_called()

    asyncio.run(exercise())
