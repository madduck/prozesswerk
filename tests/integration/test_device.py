"""Device grants are polled only by the engine, never directly by the CLI."""

import asyncio
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs

import httpx2
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.api import create_app
from prozesswerk.auth.provider import Federation
from prozesswerk.db.login import DeviceGrant
from tests.security.test_provider import CONFIG, METADATA

from .test_api import AUTH, HEADERS, NOW, SESSIONS, URL
from .test_provider_credentials import KEYS


class DeviceIssuer:
    def __init__(self) -> None:
        self.now = NOW
        self.polls = []
        self.complete = True
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = jwt.algorithms.RSAAlgorithm.to_jwk(
            self.private.public_key(), as_dict=True
        )
        self.jwks = {"keys": [{**public, "kid": "test", "alg": "RS256"}]}
        self.outcome = "success"
        self.slow_mint = False
        self.slow_mint = False

    async def wait(self, seconds: int) -> None:
        self.now += timedelta(seconds=seconds)

    def app_transport(self, engine: Engine) -> httpx2.ASGITransport:
        app = create_app(
            engine,
            AUTH,
            SESSIONS,
            clock=lambda: self.now,
            federation=Federation(provider=CONFIG, keys=KEYS),
            secrets=KEYS,
            provider_transport=httpx2.MockTransport(self.respond),
            resolver=lambda host: ["93.184.216.34"],
        )
        return httpx2.ASGITransport(app=app)

    def respond(self, request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET":
            if self.outcome == "unsupported":
                return httpx2.Response(200, json=METADATA)
            return httpx2.Response(
                200,
                json={
                    **METADATA,
                    "device_authorization_endpoint": CONFIG.issuer + "/device",
                },
            )
        assert request.headers["authorization"].startswith("Basic ")
        form = parse_qs(request.content.decode())
        if request.url.path.endswith("/device"):
            assert "openid" in form["scope"][0].split()
            if self.outcome == "offline":
                return httpx2.Response(503)
            body = {
                "device_code": "upstream-private",
                "user_code": "ABCD-EFGH",
                "verification_uri": "https://example.org/confirm",
                "expires_in": 100,
                "interval": 2,
            }
            if self.complete:
                body["verification_uri_complete"] = (
                    "https://example.org/confirm?code=ABCD-EFGH"
                )
            return httpx2.Response(200, json=body)
        assert form == {
            "grant_type": ["urn:ietf:params:oauth:grant-type:device_code"],
            "device_code": ["upstream-private"],
        }
        self.polls.append(self.now)
        if self.outcome != "success":
            return httpx2.Response(400, json={"error": self.outcome})
        if self.slow_mint:
            self.now += timedelta(seconds=1)
        claims = {
            "iss": CONFIG.issuer,
            "sub": "42",
            "aud": CONFIG.client_id,
            "name": "Jane",
            "iat": int(self.now.timestamp()),
            "exp": int(self.now.timestamp()) + 100,
        }
        signed = jwt.encode(
            claims, self.private, algorithm="RS256", headers={"kid": "test"}
        )
        return httpx2.Response(
            200,
            json={
                "access_token": "upstream-access",
                "id_token": signed,
                "refresh_token": "upstream-refresh",
                "token_type": "Bearer",
            },
        )


def test_poll_intervals_and_consumption(app_database: Engine) -> None:
    issuer = DeviceIssuer()

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=issuer.app_transport(app_database), base_url=URL, headers=HEADERS
        ) as client:
            response = await client.post("cli/device")
            assert response.status_code == 200
            assert "upstream" not in response.text
            assert response.headers["cache-control"] == "no-store"
            assert response.json()["verification_uri_complete"] == (
                "https://example.org/confirm?code=ABCD-EFGH"
            )
            request = {"ticket": response.json()["ticket"]}
            with Session(app_database) as db:
                grant = db.exec(select(DeviceGrant)).one()
                assert b"upstream-private" not in grant.ciphertext
            early = await client.post("cli/token", json=request)
            assert early.status_code == 202 and not issuer.polls
            for result, interval in [("authorization_pending", 2), ("slow_down", 7)]:
                issuer.outcome = result
                await issuer.wait(2)
                pending = await client.post("cli/token", json=request)
                assert pending.status_code == 202
                assert pending.json() == {"interval": interval}
            issuer.outcome = "success"
            await issuer.wait(7)
            success = await client.post("cli/token", json=request)
            assert success.status_code == 200 and "upstream" not in success.text
            assert (await client.post("cli/token", json=request)).status_code == 401
            assert len(issuer.polls) == 3

    with patch.object(jwt.PyJWKClient, "fetch_data", return_value=issuer.jwks):
        asyncio.run(exercise())


def test_device_grant_without_complete_uri(app_database: Engine) -> None:
    issuer = DeviceIssuer()
    issuer.complete = False

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=issuer.app_transport(app_database), base_url=URL, headers=HEADERS
        ) as client:
            response = await client.post("cli/device")
            assert response.status_code == 200
            assert response.json()["verification_uri_complete"] is None

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "outcome",
    ["access_denied", "expired", "unsupported", "offline", "corrupt", "disabled"],
)
def test_device_errors(app_database: Engine, outcome: str) -> None:
    issuer = DeviceIssuer()
    issuer.outcome = outcome

    async def exercise() -> None:
        transport = issuer.app_transport(app_database)
        if outcome == "disabled":
            transport = httpx2.ASGITransport(
                app=create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)
            )
        async with httpx2.AsyncClient(
            transport=transport, base_url=URL, headers=HEADERS
        ) as client:
            response = await client.post("cli/device")
            if outcome in ("unsupported", "disabled", "offline"):
                assert (
                    response.status_code
                    == {"unsupported": 501, "disabled": 404, "offline": 503}[outcome]
                )
                return
            if outcome == "corrupt":
                with Session(app_database) as db, db.begin():
                    db.exec(select(DeviceGrant)).one().ciphertext = b"z" * 42
            await issuer.wait(100 if outcome == "expired" else 2)
            assert (
                await client.post(
                    "cli/token", json={"ticket": response.json()["ticket"]}
                )
            ).status_code == 401
            assert len(issuer.polls) == int(outcome == "access_denied")
            with Session(app_database) as db:
                assert db.exec(select(DeviceGrant)).first() is None

    asyncio.run(exercise())


def test_token_issued_during_poll_is_accepted(app_database: Engine) -> None:
    issuer = DeviceIssuer()

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=issuer.app_transport(app_database), base_url=URL, headers=HEADERS
        ) as client:
            ticket = (await client.post("cli/device")).json()["ticket"]
            await issuer.wait(2)
            issuer.slow_mint = True
            success = await client.post("cli/token", json={"ticket": ticket})
            assert success.status_code == 200

    with patch.object(jwt.PyJWKClient, "fetch_data", return_value=issuer.jwks):
        asyncio.run(exercise())
