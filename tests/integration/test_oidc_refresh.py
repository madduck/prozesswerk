"""Refresh exchanges use only server-side credentials and a fixed identity."""

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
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
from prozesswerk.auth.sessions import issue_oidc, refresh_local
from prozesswerk.config.auth import AuthConfig
from prozesswerk.config.oidc import OIDCConfig
from prozesswerk.db.identity import Identity
from prozesswerk.db.sessions import LoginSession, ProviderCredential
from tests.security.test_provider import CONFIG, METADATA

from .test_api import HEADERS, NOW, SESSIONS, URL
from .test_provider_credentials import KEYS

CLAIMS = {
    "iss": CONFIG.issuer,
    "sub": "42",
    "name": "Jane",
    "groups": ["Administrators"],
}


def _issue(engine: Engine) -> str:
    with Session(engine) as db, db.begin():
        return issue_oidc(
            db, SESSIONS, OIDCConfig(), KEYS, CLAIMS, "server-only", at=NOW
        ).refresh_token


def _client(engine: Engine, handler: httpx2.MockTransport) -> httpx2.AsyncClient:
    app = create_app(
        engine,
        AuthConfig(),
        SESSIONS,
        clock=lambda: NOW,
        federation=Federation(provider=CONFIG, keys=KEYS),
        provider_transport=handler,
    )
    return httpx2.AsyncClient(
        base_url=URL, headers=HEADERS, transport=httpx2.ASGITransport(app=app)
    )


def test_rotation_and_userinfo(
    app_database: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    secrets = [CONFIG.client_secret.get_secret_value()]
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key(), as_dict=True)
    first = _issue(app_database)
    exchanges = []
    info = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        if str(request.url) == METADATA["userinfo_endpoint"]:
            info.append(request.headers["authorization"])
            return httpx2.Response(
                200,
                json={"sub": "42", "name": "Fallback", "groups": ["Administrators"]},
            )
        if request.method == "GET":
            return httpx2.Response(200, json=METADATA)
        assert str(request.url) == METADATA["token_endpoint"]
        form = parse_qs(request.content.decode())
        assert form["grant_type"] == ["refresh_token"]
        exchanges.append(form["refresh_token"][0])
        result = {"access_token": "upstream-access", "token_type": "Bearer"}
        if len(exchanges) == 1:
            claims = {
                **CLAIMS,
                "groups": [],
                "name": "Updated",
                "iat": int(NOW.timestamp()),
                "exp": int(NOW.timestamp()) + 120,
                "aud": CONFIG.client_id,
            }
            signed = jwt.encode(
                claims, private, algorithm="RS256", headers={"kid": "test"}
            )
            secrets.append(signed)
            result.update(
                id_token=signed,
                refresh_token="new-secret",
            )
        return httpx2.Response(200, json=result)

    async def exercise() -> None:
        async with _client(app_database, httpx2.MockTransport(respond)) as client:
            current = first
            for name in ["Updated", "Fallback", "Fallback"]:
                response = await client.post("refresh", json={"refresh_token": current})
                assert response.status_code == 200
                assert "new-secret" not in response.text
                assert current != response.json()["refresh_token"]
                current = response.json()["refresh_token"]
                user = await client.get(
                    "me",
                    headers={
                        "Authorization": "Bearer " + response.json()["access_token"]
                    },
                )
                assert user.json()["display_name"] == name
                assert user.json()["is_admin"] == (name == "Fallback")
            assert (
                await client.post("refresh", json={"refresh_token": first})
            ).status_code == 401
            assert (
                await client.post("refresh", json={"refresh_token": current})
            ).status_code == 401

    with patch.object(
        jwt.PyJWKClient,
        "fetch_data",
        return_value={"keys": [{**public, "kid": "test", "alg": "RS256"}]},
    ):
        asyncio.run(exercise())
    assert exchanges == ["server-only", "new-secret", "new-secret"]
    assert info == ["Bearer upstream-access"] * 2
    assert METADATA["token_endpoint"] in caplog.text
    assert all(
        value not in caplog.text
        for value in [first, "server-only", "new-secret", "upstream-access", *secrets]
    )


def test_expired_refresh_erases_credential_without_provider_call(
    app_database: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="prozesswerk.auth.sessions")
    token = _issue(app_database)
    with Session(app_database) as db, db.begin():
        expired = db.exec(select(LoginSession)).one()
        original_expiry = expired.expires_at
        session_id = expired.id

    def no_exchange(request: httpx2.Request) -> httpx2.Response:
        pytest.fail("Expired session contacted the identity provider")

    app = create_app(
        app_database,
        AuthConfig(),
        SESSIONS,
        clock=lambda: original_expiry,
        federation=Federation(provider=CONFIG, keys=KEYS),
        provider_transport=httpx2.MockTransport(no_exchange),
    )

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=URL, headers=HEADERS
        ) as client:
            response = await client.post("refresh", json={"refresh_token": token})
            assert response.status_code == 401

    asyncio.run(exercise())
    assert "ended: it expired." in caplog.text
    with Session(app_database) as db:
        row = db.get(LoginSession, session_id)
        assert row.expires_at == original_expiry
        assert row.revoked_at is None
        assert db.get(ProviderCredential, session_id) is None


def test_local_only_refresh_rejects_provider_token(
    app_database: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="prozesswerk.auth.sessions")
    token = _issue(app_database)
    with Session(app_database) as db, db.begin():
        assert refresh_local(db, SESSIONS, token, at=NOW, enabled=True) is None
    assert "refused: the provider is not configured." in caplog.text


@pytest.mark.parametrize(
    "case",
    [
        "invalid_grant",
        "wrong_subject",
        "missing_endpoint",
        "invalid_groups",
        "tampered",
        "bad_id",
        "offline",
        "missing_credential",
        "empty_replacement",
        "ambiguous_identity",
    ],
)
def test_rejected_exchange(
    app_database: Engine, case: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="prozesswerk.auth.sessions")
    token = _issue(app_database)
    if case == "missing_credential":
        with Session(app_database) as db, db.begin():
            db.delete(db.exec(select(ProviderCredential)).one())
    if case == "ambiguous_identity":
        with Session(app_database) as db, db.begin():
            original = db.exec(select(Identity)).one()
            db.add(
                Identity(
                    user_id=original.user_id,
                    provider=original.provider,
                    subject="second",
                )
            )
    if case == "tampered":
        with Session(app_database) as db, db.begin():
            db.exec(select(ProviderCredential)).one().ciphertext = b"z" * 42

    def respond(request: httpx2.Request) -> httpx2.Response:
        if str(request.url) == METADATA["userinfo_endpoint"]:
            return httpx2.Response(
                200,
                json={"sub": "other"}
                if case == "wrong_subject"
                else {"sub": "42", "groups": "bad"},
            )
        if request.method == "GET":
            return httpx2.Response(
                200,
                json={**METADATA, "userinfo_endpoint": None}
                if case == "missing_endpoint"
                else METADATA,
            )
        if case == "offline":
            raise httpx2.ReadTimeout("test")
        if case == "invalid_grant":
            return httpx2.Response(400, json={"error": "invalid_grant"})
        if case == "empty_replacement":
            return httpx2.Response(200, json={"access_token": "a", "refresh_token": ""})
        if case == "bad_id":
            return httpx2.Response(
                200, json={"access_token": "a", "id_token": "invalid"}
            )
        return httpx2.Response(200, json={"access_token": "a"})

    async def exercise() -> None:
        async with _client(app_database, httpx2.MockTransport(respond)) as client:
            response = await client.post("refresh", json={"refresh_token": token})
            assert response.status_code == 401

    asyncio.run(exercise())
    with Session(app_database) as db:
        assert db.exec(select(LoginSession)).one().revoked_at == NOW
        assert db.exec(select(ProviderCredential)).first() is None
    assert "revoked: the provider refresh failed." in caplog.text


def test_concurrent_provider_refresh(app_database: Engine) -> None:
    token = _issue(app_database)
    exchanges = []
    ready = Barrier(2, timeout=10)

    def respond(request: httpx2.Request) -> httpx2.Response:
        if str(request.url) == METADATA["userinfo_endpoint"]:
            return httpx2.Response(200, json=CLAIMS)
        if request.method == "GET":
            return httpx2.Response(200, json=METADATA)
        exchanges.append(request.url)
        return httpx2.Response(200, json={"access_token": "a"})

    def attempt(_: int) -> int:
        async def exercise() -> int:
            async with _client(app_database, httpx2.MockTransport(respond)) as client:
                ready.wait()
                return (
                    await client.post("refresh", json={"refresh_token": token})
                ).status_code

        return asyncio.run(exercise())

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, range(2))) == [200, 401]
    assert len(exchanges) == 1
    with Session(app_database) as db:
        assert db.exec(select(LoginSession)).one().revoked_at == NOW
        assert db.exec(select(ProviderCredential)).first() is None


def test_id_token_issued_during_refresh_is_accepted(app_database: Engine) -> None:
    # The provider mints the ID token one second after the request started.
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key(), as_dict=True)
    token = _issue(app_database)
    exchanged = []

    def clock() -> datetime:
        return NOW + timedelta(seconds=1) if exchanged else NOW

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET":
            return httpx2.Response(200, json=METADATA)
        assert str(request.url) == METADATA["token_endpoint"]
        exchanged.append(True)
        issued = int(clock().timestamp())
        signed = jwt.encode(
            {**CLAIMS, "aud": CONFIG.client_id, "iat": issued, "exp": issued + 120},
            private,
            algorithm="RS256",
            headers={"kid": "test"},
        )
        return httpx2.Response(
            200,
            json={
                "access_token": "upstream-access",
                "token_type": "Bearer",
                "id_token": signed,
                "refresh_token": "new-secret",
            },
        )

    app = create_app(
        app_database,
        AuthConfig(),
        SESSIONS,
        clock=clock,
        federation=Federation(provider=CONFIG, keys=KEYS),
        provider_transport=httpx2.MockTransport(respond),
    )

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=URL, headers=HEADERS
        ) as client:
            response = await client.post("refresh", json={"refresh_token": token})
            assert response.status_code == 200

    with patch.object(
        jwt.PyJWKClient,
        "fetch_data",
        return_value={"keys": [{**public, "kid": "test", "alg": "RS256"}]},
    ):
        asyncio.run(exercise())
    assert exchanged
