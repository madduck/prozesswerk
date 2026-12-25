"""Browser redirects, one-use state, provider exchange and engine cookies."""

import asyncio
from base64 import urlsafe_b64encode
from datetime import timedelta
from hashlib import sha256
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx2
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.api import create_app
from prozesswerk.auth.provider import Federation
from prozesswerk.config.auth import AuthConfig
from prozesswerk.db.identity import User
from tests.security.test_provider import CALLBACK, CONFIG, METADATA

from .test_api import AUTH, CREDS, HEADERS, NOW, SESSIONS, URL
from .test_provider_credentials import KEYS


@pytest.mark.story("US-AUTH-02")
def test_chooser(app_database: Engine) -> None:
    async def exercise() -> None:
        for local, oidc in [(True, True), (True, False), (False, True)]:
            app = create_app(
                app_database,
                AUTH if local else AuthConfig(),
                SESSIONS,
                clock=lambda: NOW,
                federation=Federation(provider=CONFIG, keys=KEYS) if oidc else None,
            )
            async with httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app), base_url=URL
            ) as client:
                chooser = await client.get("login?all=1")
                assert chooser.status_code == 200
                assert ("<form" in chooser.text) == local
                assert ("href=" in chooser.text) == oidc
                assert "frame-ancestors" in chooser.headers["content-security-policy"]
                assert "no-store" in chooser.headers["cache-control"]
                if not local:
                    assert (await client.post("local/login")).status_code == 404
                    assert (
                        await client.post("local/login", headers=HEADERS, json={})
                    ).status_code == 404
                    assert "/api/v1/auth/local/login" not in app.openapi()["paths"]
                    assert (
                        await client.post(
                            "local/login?all=1", headers=HEADERS, json=CREDS
                        )
                    ).status_code == 404
                if not oidc:
                    assert (await client.get("login")).status_code == 200
                    assert (
                        await client.get("callback?code=x&state=y")
                    ).status_code == 404
                for target in [
                    "//example.org",
                    "/\\example.org",
                    "https://example.org",
                    "/\n/other",
                    "/%2fexample.org",
                ]:
                    assert (
                        await client.get(
                            "login", params={"return_to": target, "all": 1}
                        )
                    ).status_code == 400

    asyncio.run(exercise())


@pytest.mark.story("US-AUTH-02")
def test_methods_report_enabled_sign_in_without_a_token(app_database: Engine) -> None:
    async def exercise() -> None:
        for local, oidc in [(True, True), (True, False), (False, True)]:
            app = create_app(
                app_database,
                AUTH if local else AuthConfig(),
                SESSIONS,
                clock=lambda: NOW,
                federation=Federation(provider=CONFIG, keys=KEYS) if oidc else None,
            )
            async with httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app), base_url=URL
            ) as client:
                response = await client.get("methods")
                assert response.status_code == 200
                assert response.json() == {
                    "oidc": oidc,
                    "local": local,
                    "password_min_length": 12,
                }

    asyncio.run(exercise())


@pytest.mark.story("US-AUTH-02")
@pytest.mark.parametrize("minimum", [12, 16])
def test_methods_publish_password_minimum_without_a_token(
    app_database: Engine, minimum: int
) -> None:
    auth = AUTH.model_copy(update={"password_min_length": minimum})
    app = create_app(app_database, auth, SESSIONS, clock=lambda: NOW)

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=URL
        ) as client:
            response = await client.get("methods")
            assert response.status_code == 200
            assert response.json()["password_min_length"] == minimum

    asyncio.run(exercise())
    schema = app.openapi()["components"]["schemas"]["SignInMethods"]
    assert schema["properties"]["password_min_length"]["type"] == "integer"


def test_discovery_outage_keeps_local_chooser_available(app_database: Engine) -> None:
    transport = httpx2.MockTransport(lambda request: httpx2.Response(503))
    app = create_app(
        app_database,
        AUTH,
        SESSIONS,
        clock=lambda: NOW,
        federation=Federation(provider=CONFIG, keys=KEYS),
        provider_transport=transport,
    )

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=URL
        ) as client:
            login = await client.get("login", params={"callback": CALLBACK})
            assert login.status_code == 503
            assert "<form" in (await client.get("login?all=1")).text

    asyncio.run(exercise())


@pytest.mark.story("US-AUTH-01")
@pytest.mark.parametrize("origin", ["", "https://ui.example.org"])
def test_oidc_browser(app_database: Engine, origin: str) -> None:
    target = origin + "/tasks/1?view=full"
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key(), as_dict=True)
    now = NOW
    exchanges = []
    query = {}

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET":
            return httpx2.Response(200, json=METADATA)
        body = parse_qs(request.content.decode())
        code = body["code"][0]
        exchanges.append(code)
        verifier = body["code_verifier"][0]
        assert body["redirect_uri"] == [CALLBACK]
        assert query["code_challenge"] == [
            urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")
        ]
        if code == "offline":
            raise httpx2.ConnectTimeout("test")
        if code == "rejected":
            return httpx2.Response(400, json={"error": "invalid_grant"})
        claims = {
            "iss": CONFIG.issuer,
            "sub": "42",
            "aud": CONFIG.client_id,
            "name": "Jane",
            "iat": int(now.timestamp()),
            "exp": int(now.timestamp()) + 100,
            "nonce": query["nonce"][0] if code != "bad" else "wrong",
        }
        signed = jwt.encode(claims, private, algorithm="RS256", headers={"kid": "test"})
        return httpx2.Response(
            200,
            json={
                "access_token": "upstream",
                "id_token": signed,
                "refresh_token": "provider-secret",
                "token_type": "Bearer",
            },
        )

    app = create_app(
        app_database,
        AuthConfig(browser_origins=frozenset({origin}) if origin else frozenset()),
        SESSIONS,
        clock=lambda: now,
        federation=Federation(provider=CONFIG, keys=KEYS),
        provider_transport=httpx2.MockTransport(respond),
    )

    async def exercise() -> None:
        nonlocal query, now
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=URL
        ) as client:

            async def begin() -> str:
                nonlocal query
                response = await client.get(
                    "login", params={"return_to": target, "callback": CALLBACK}
                )
                assert response.status_code == 303
                assert response.headers["location"].startswith(
                    METADATA["authorization_endpoint"] + "?"
                )
                query = parse_qs(urlsplit(response.headers["location"]).query)
                assert query["redirect_uri"] == [CALLBACK]
                assert "httponly" in response.headers["set-cookie"].lower()
                return query["state"][0]

            state = await begin()
            assert (await client.get("callback?code=x&state=wrong")).status_code == 400
            client.cookies.clear()
            assert (
                await client.get("callback", params={"state": state, "code": "x"})
            ).status_code == 400
            state = await begin()
            now += timedelta(minutes=11)
            assert (
                await client.get("callback", params={"state": state, "code": "expired"})
            ).status_code == 400
            assert not exchanges
            state = await begin()
            assert (
                await client.get("callback", params={"state": state, "code": "offline"})
            ).status_code == 503
            for code in ["bad", "rejected"]:
                state = await begin()
                assert (
                    await client.get("callback", params={"state": state, "code": code})
                ).status_code == 401
            with Session(app_database) as db:
                assert db.exec(select(User)).first() is None
            state = await begin()
            old = dict(client.cookies)
            params = {"state": state, "code": "success"}
            response = await client.get("callback", params=params)
            assert response.status_code == 303
            assert response.headers["location"] == target
            assert "provider-secret" not in str(response.headers)
            assert set(client.cookies) == {"__Host-pw-access", "__Host-pw-refresh"}
            assert (await client.get("me")).json()["display_name"] == "Jane"
            client.cookies.clear()
            client.cookies.update(old)
            assert (await client.get("callback", params=params)).status_code == 400
            assert exchanges == ["offline", "bad", "rejected", "success"]

    with patch.object(
        jwt.PyJWKClient,
        "fetch_data",
        return_value={"keys": [{**public, "kid": "test", "alg": "RS256"}]},
    ):
        asyncio.run(exercise())


@pytest.mark.story("US-AUTH-01")
@pytest.mark.parametrize(
    "callback",
    [
        "",
        "http://example.org/api/v1/auth/callback",
        "https://user@example.org/api/v1/auth/callback",
        "https://example.org/api/v1/auth/callback#fragment",
    ],
)
def test_login_refuses_a_callback_the_engine_cannot_use(
    app_database: Engine, callback: str
) -> None:
    app = create_app(
        app_database,
        AuthConfig(),
        SESSIONS,
        clock=lambda: NOW,
        federation=Federation(provider=CONFIG, keys=KEYS),
    )

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=URL
        ) as client:
            response = await client.get(
                "login", params={"return_to": "/", "callback": callback}
            )
            assert response.status_code == 400
            assert "location" not in response.headers

    asyncio.run(exercise())


@pytest.mark.story("US-AUTH-02")
def test_chooser_link_carries_the_callback(app_database: Engine) -> None:
    app = create_app(
        app_database,
        AuthConfig(),
        SESSIONS,
        clock=lambda: NOW,
        federation=Federation(provider=CONFIG, keys=KEYS),
    )

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=URL
        ) as client:
            chooser = await client.get(
                "login", params={"all": 1, "return_to": "/", "callback": CALLBACK}
            )
            assert (
                "callback=https%3A%2F%2Fexample.org%2Fapi%2Fv1%2Fauth%2Fcallback"
                in (chooser.text)
            )

    asyncio.run(exercise())


@pytest.mark.story("US-AUTH-12")
@pytest.mark.parametrize("origin", ["", "https://ui.example.org"])
def test_failed_sign_on_returns_to_the_interface(
    app_database: Engine, origin: str
) -> None:
    """Each failure leads to the checked address, with a code and nothing else."""
    now = NOW
    outage = False

    def respond(request: httpx2.Request) -> httpx2.Response:
        if outage:
            raise httpx2.ConnectTimeout("test")
        if request.method == "GET":
            return httpx2.Response(200, json=METADATA)
        return httpx2.Response(400, json={"error": "invalid_grant"})

    app = create_app(
        app_database,
        AuthConfig(browser_origins=frozenset({origin}) if origin else frozenset()),
        SESSIONS,
        clock=lambda: now,
        federation=Federation(provider=CONFIG, keys=KEYS),
        provider_transport=httpx2.MockTransport(respond),
    )
    page = origin + "/login?next=%2Fruns"

    async def exercise() -> None:
        nonlocal now, outage
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=URL
        ) as client:

            async def begin(failure_to: str | None = page) -> httpx2.Response:
                params = {"callback": CALLBACK}
                if failure_to is not None:
                    params["failure_to"] = failure_to
                return await client.get("login", params=params)

            async def state(failure_to: str | None = page) -> str:
                location = (await begin(failure_to)).headers["location"]
                return parse_qs(urlsplit(location).query)["state"][0]

            async def back(**answer: str) -> httpx2.Response:
                return await client.get("callback", params=answer)

            def leads_back(response: httpx2.Response, outcome: str) -> None:
                assert response.status_code == 303
                assert response.headers["location"] == f"{page}&login_error={outcome}"
                assert response.headers["cache-control"] == "no-store"

            # An unknown attempt has no checked address, even with one in the request.
            known = await state()
            unknown = await back(state="other", error="access_denied", failure_to="/x")
            assert unknown.status_code == 400

            # The provider's own words stay out of the address.
            cancelled = await back(
                state=known, error="access_denied", error_description="secret text"
            )
            leads_back(cancelled, "cancelled")
            assert "__Host-pw-login" not in client.cookies
            assert (await back(state=known, error="access_denied")).status_code == 400

            for error, outcome in [
                ("server_error", "unavailable"),
                ("temporarily_unavailable", "unavailable"),
                ("invalid_scope", "refused"),
            ]:
                leads_back(await back(state=await state(), error=error), outcome)
            leads_back(await back(state=await state(), code="rejected"), "refused")

            old = await state()
            now += timedelta(minutes=11)
            leads_back(await back(state=old, code="late"), "expired")

            # Neither an answer nor an error is not a provider's response.
            assert (await back(state=await state())).status_code == 422

            # Without the parameter, a failure stays a JSON problem.
            plain = await back(state=await state(None), error="access_denied")
            assert plain.status_code == 401
            assert plain.headers["content-type"] == "application/problem+json"

            pending = await state()
            outage = True
            leads_back(await back(state=pending, code="offline"), "unavailable")

    asyncio.run(exercise())


@pytest.mark.story("US-AUTH-12")
def test_sign_on_that_cannot_start_returns_to_the_interface(
    app_database: Engine,
) -> None:
    """The provider is asked for its endpoints first, and may already fail then."""
    app = create_app(
        app_database,
        AuthConfig(),
        SESSIONS,
        clock=lambda: NOW,
        federation=Federation(provider=CONFIG, keys=KEYS),
        provider_transport=httpx2.MockTransport(lambda _: httpx2.Response(503)),
    )

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=URL
        ) as client:
            params = {"callback": CALLBACK, "failure_to": "/login"}
            response = await client.get("login", params=params)
            assert response.status_code == 303
            assert response.headers["location"] == "/login?login_error=unavailable"
            # The chooser hands the address on to its own link.
            chooser = await client.get("login", params={**params, "all": 1})
            assert "failure_to=%2Flogin" in chooser.text

    asyncio.run(exercise())
