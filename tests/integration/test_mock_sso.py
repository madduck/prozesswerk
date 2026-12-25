"""The mock identity provider for browser tests behaves as a provider does."""

import asyncio
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from sqlalchemy import Engine

from scripts.sso import ISSUER, make_code, mock_app, mock_keys
from tests.contract.test_app import SERVER_ENV

from .test_api import HEADERS, URL

_CALLBACK = "https://example.org/api/v1/auth/callback"


def test_mock_sign_in_renewal_and_refusal(
    app_database: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in SERVER_ENV.items():
        monkeypatch.setenv(name, value)
    app = mock_app(app_database)

    async def sign_in(
        client: httpx2.AsyncClient, renewed: dict[str, object] | None
    ) -> None:
        start = await client.get("login", params={"callback": _CALLBACK})
        assert start.headers["location"].startswith(f"{ISSUER}/authorize?")
        query = {
            name: value[0]
            for name, value in parse_qs(
                urlsplit(start.headers["location"]).query
            ).items()
        }
        code = make_code(
            {"sub": "ada", "name": "Ada"},
            nonce=query["nonce"],
            challenge=query["code_challenge"],
            renewed=renewed,
        )
        done = await client.get(
            "callback", params={"state": query["state"], "code": code}
        )
        assert done.status_code == 303

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=URL
        ) as client:
            cookie = {**HEADERS, "X-Prozesswerk-Session": "cookie"}
            await sign_in(client, {"sub": "ada", "name": "Ada Married"})
            assert (await client.get("me")).json()["display_name"] == "Ada"
            assert (await client.post("refresh", headers=cookie)).status_code == 204
            assert (await client.get("me")).json()["display_name"] == "Ada Married"
            await sign_in(client, None)
            assert (await client.post("refresh", headers=cookie)).status_code == 401

    with mock_keys():
        asyncio.run(exercise())
