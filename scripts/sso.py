"""Serve the engine with a mock identity provider, for development only.

Run from the repository root, with the settings of the development database:

    set -a; . ./env.example; set +a
    export PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST=1
    uv run --locked pwk_sso

The engine listens on port 8003 and the provider's sign-in page on port 8004.
That page signs in as anybody without a password, so both listen on 127.0.0.1
only. Never use this with real data.

The engine needs an HTTPS issuer, so the provider makes its own certificate at
each start. A browser warns about it once. The engine itself asks the provider
within this process. The code and the refresh token hold everything that the
provider needs to know, so it keeps no state.
"""

import argparse
import json
from base64 import b64encode, urlsafe_b64decode, urlsafe_b64encode
from contextlib import AbstractContextManager
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from html import escape
from pathlib import Path
from secrets import token_bytes
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode

import httpx2
import jwt
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import SecretStr
from sqlalchemy import Engine

from prozesswerk.api import create_app
from prozesswerk.api.server import ServerSettings
from prozesswerk.auth.credentials import CredentialKeys
from prozesswerk.auth.provider import Federation
from prozesswerk.config.oidc import ProviderConfig
from prozesswerk.db.engine import database_engine

_PORT = 8004
ISSUER = f"https://localhost:{_PORT}"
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


_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<title>Mock identity provider</title><h1>Mock identity provider</h1>
<form action="/finish">{hidden}
<p><label>Account <input name="sub" value="ada" required></label>
<p><label>Name <input name="name" value="Ada" required></label>
<p><label>Groups, separated by commas <input name="groups"></label>
<p><label>Groups after a refresh <input name="later_groups"></label>
<p><label><input type="checkbox" name="disabled"> Refuse a refresh, as for a
disabled account</label>
<p><button name="decision" value="allow">Sign in</button>
<button name="decision" value="deny" formnovalidate>Cancel</button>
</form></html>"""


def provider_app() -> FastAPI:
    """Build the provider's sign-in page."""
    app = FastAPI(openapi_url=None)

    @app.get("/authorize")
    def authorize(request: Request) -> HTMLResponse:
        hidden = "".join(
            f'<input type="hidden" name="{name}" value="{escape(value)}">'
            for name in ("redirect_uri", "state", "nonce", "code_challenge")
            if (value := request.query_params[name])
        )
        return HTMLResponse(_PAGE.format(hidden=hidden))

    @app.get("/finish")
    def finish(request: Request) -> RedirectResponse:
        form = request.query_params
        answer = {"state": form["state"]}
        if form["decision"] == "allow":
            person = {"sub": form["sub"], "name": form["name"]}
            later = person | {"groups": _names(form["later_groups"])}
            answer["code"] = _pack(
                {
                    "claims": person | {"groups": _names(form["groups"])},
                    "nonce": form["nonce"],
                    "challenge": form["code_challenge"],
                    "renewed": None if "disabled" in form else later,
                }
            )
        else:
            answer["error"] = "access_denied"
        return RedirectResponse(
            f"{form['redirect_uri']}?{urlencode(answer)}", status_code=303
        )

    return app


def _names(text: str) -> list[str]:
    return [name.strip() for name in text.split(",") if name.strip()]


def _pack(grant: dict[str, object]) -> str:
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


def _certificate(folder: Path) -> tuple[Path, Path]:
    """Write a certificate for localhost and its key, valid for one day."""
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(_KEY.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False
        )
        .sign(_KEY, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    certificate_file, key_file = folder / "certificate.pem", folder / "key.pem"
    certificate_file.write_bytes(certificate.public_bytes(pem))
    key_file.write_bytes(
        _KEY.private_bytes(
            pem,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return certificate_file, key_file


def main() -> None:
    """Serve the engine and the mock provider until interrupted."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8003, help="port of the engine")
    port = parser.parse_args().port
    data_url = ServerSettings().data_database_url
    reader = database_engine(data_url) if data_url else None
    with TemporaryDirectory() as folder, mock_keys():
        certificate, key = _certificate(Path(folder))
        provider = uvicorn.Server(
            uvicorn.Config(
                provider_app(),
                host="127.0.0.1",
                port=_PORT,
                ssl_certfile=certificate,
                ssl_keyfile=key,
                access_log=False,
            )
        )
        Thread(target=provider.run, daemon=True).start()
        # Callbacks carry a code in the query, so requests are not logged.
        uvicorn.run(
            mock_app(database_engine(), reader),
            host="127.0.0.1",
            port=port,
            access_log=False,
            timeout_graceful_shutdown=1,  # A browser may still be connected.
        )


if __name__ == "__main__":
    main()
