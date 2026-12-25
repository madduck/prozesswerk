"""Serve the engine with a mock identity provider, for browser tests only.

Run from the repository root, with the settings of the development database:

    set -a; . ./.dev/server.env; set +a
    export PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST=1
    uv run --locked python -m scripts.sso --port 8003

Anyone who can reach the port can sign in as anybody the mock knows, so it
listens on 127.0.0.1 only. Never use it with real data.

The issuer is `https://id.example.org/mock`, which does not exist. The engine's
requests to it are answered in this process. The browser's visit to its
`/authorize` page is not: the browser test answers that, and sends the browser
back to `redirect_uri` with a `code` from `make_code`. The code holds everything
that the mock needs to know, so the mock keeps no state.
"""

import argparse
import json
from base64 import b64encode, urlsafe_b64decode, urlsafe_b64encode
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from hashlib import sha256
from secrets import token_bytes
from unittest.mock import patch
from urllib.parse import parse_qs

import httpx2
import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import Engine

from prozesswerk.api import create_app
from prozesswerk.api.server import ServerSettings
from prozesswerk.auth.credentials import CredentialKeys
from prozesswerk.auth.provider import Federation
from prozesswerk.config.oidc import ProviderConfig
from prozesswerk.db.engine import database_engine

ISSUER = "https://id.example.org/mock"
CLIENT = "prozesswerk"
_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_JWKS = {
    "keys": [
        {
            **jwt.algorithms.RSAAlgorithm.to_jwk(_KEY.public_key(), as_dict=True),
            "kid": "mock",
            "alg": "RS256",
        }
    ]
}


def make_code(
    claims: dict[str, object],
    *,
    nonce: str,
    challenge: str,
    renewed: dict[str, object] | None,
) -> str:
    """Return a code that signs in with ``claims``.

    ``renewed`` holds the claims for every later refresh. With None, the provider
    refuses the refresh, as it does for a disabled account.
    """
    grant = {
        "claims": claims,
        "nonce": nonce,
        "challenge": challenge,
        "renewed": renewed,
    }
    return urlsafe_b64encode(json.dumps(grant).encode()).decode()


def _challenge(verifier: str) -> str:
    return urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")


def _respond(request: httpx2.Request) -> httpx2.Response:
    """Answer discovery and token requests as a provider does."""
    if request.method == "GET":
        return httpx2.Response(
            200,
            json={
                "issuer": ISSUER,
                "authorization_endpoint": f"{ISSUER}/authorize",
                "token_endpoint": f"{ISSUER}/token",
                "jwks_uri": f"{ISSUER}/keys",
            },
        )
    form = {
        name: value[0] for name, value in parse_qs(request.content.decode()).items()
    }
    refresh = form["grant_type"] == "refresh_token"
    token = form["refresh_token" if refresh else "code"]
    grant = json.loads(urlsafe_b64decode(token))
    claims = grant["renewed"] if refresh else grant["claims"]
    if claims is None or (
        not refresh and _challenge(form["code_verifier"]) != grant["challenge"]
    ):
        return httpx2.Response(400, json={"error": "invalid_grant"})
    now = int(datetime.now(UTC).timestamp())
    signed = jwt.encode(
        {
            **claims,
            **({} if refresh else {"nonce": grant["nonce"]}),
            "iss": ISSUER,
            "aud": CLIENT,
            "iat": now,
            "exp": now + 300,
        },
        _KEY,
        algorithm="RS256",
        headers={"kid": "mock"},
    )
    return httpx2.Response(
        200,
        json={
            "access_token": "unused",
            "token_type": "Bearer",
            "id_token": signed,
            "refresh_token": token,
        },
    )


def mock_keys() -> AbstractContextManager[object]:
    """Serve the public key without a request. PyJWKClient takes no transport."""
    return patch.object(jwt.PyJWKClient, "fetch_data", return_value=_JWKS)


def mock_app(engine: Engine, reader: Engine | None = None) -> FastAPI:
    """Build the engine from its usual settings, with the mock as its provider."""
    settings = ServerSettings()
    return create_app(
        engine,
        settings.auth,
        settings.session,
        clock=lambda: datetime.now(UTC),
        cleanup=settings.cleanup,
        data_engine=reader,
        federation=Federation(
            provider=ProviderConfig(
                issuer=ISSUER, client_id=CLIENT, client_secret=SecretStr("mock")
            ),
            keys=CredentialKeys(
                active="mock",
                keys={"mock": SecretStr(b64encode(token_bytes(32)).decode())},
            ),
        ),
        secrets=settings.secrets,
        provider_transport=httpx2.MockTransport(_respond),
    )


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8003)
    port = parser.parse_args().port
    data_url = ServerSettings().data_database_url
    reader = database_engine(data_url) if data_url else None
    with mock_keys():
        uvicorn.run(mock_app(database_engine(), reader), host="127.0.0.1", port=port)


if __name__ == "__main__":
    _main()
