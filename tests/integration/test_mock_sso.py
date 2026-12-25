"""The mock identity provider for browser tests behaves as a provider does."""

import asyncio
from urllib.parse import parse_qsl, urlsplit

import httpx2
import pytest
from sqlalchemy import Engine

from scripts.sso import ISSUER, mock_app, mock_keys, provider_app
from tests.contract.test_app import SERVER_ENV

from .test_api import HEADERS, URL

_CALLBACK = "https://example.org/api/v1/auth/callback"


def test_mock_sign_in_renewal_and_refusal(
    app_database: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in SERVER_ENV.items():
        monkeypatch.setenv(name, value)
    engine = httpx2.ASGITransport(app=mock_app(app_database))
    provider = httpx2.ASGITransport(app=provider_app())

    async def exercise() -> None:
        async with (
            httpx2.AsyncClient(transport=engine, base_url=URL) as client,
            httpx2.AsyncClient(transport=provider, base_url=ISSUER) as idp,
        ):

            async def refresh() -> int:
                headers = {**HEADERS, "X-Prozesswerk-Session": "cookie"}
                return (await client.post("refresh", headers=headers)).status_code

            async def answer(**form: str) -> dict[str, str]:
                """Fill in the provider's page, and return what it sends back."""
                start = await client.get("login", params={"callback": _CALLBACK})
                assert start.headers["location"].startswith(f"{ISSUER}/authorize?")
                page = await idp.get(start.headers["location"])
                asked = dict(parse_qsl(urlsplit(start.headers["location"]).query))
                assert asked["state"] in page.text
                done = await idp.get(
                    "/finish",
                    params=asked
                    | {"sub": "ada", "name": "Ada", "groups": "", "later_groups": ""}
                    | form,
                )
                assert done.headers["location"].startswith(f"{_CALLBACK}?")
                return dict(parse_qsl(urlsplit(done.headers["location"]).query))

            back = await answer(decision="allow", groups="Administrators, Unknown")
            assert (await client.get("callback", params=back)).status_code == 303
            me = (await client.get("me")).json()
            assert (me["display_name"], me["groups"]) == ("Ada", ["Administrators"])
            assert await refresh() == 204
            assert (await client.get("me")).json()["groups"] == []

            back = await answer(decision="allow", disabled="on")
            assert (await client.get("callback", params=back)).status_code == 303
            assert await refresh() == 401

            assert (await answer(decision="deny"))["error"] == "access_denied"

    with mock_keys():
        asyncio.run(exercise())
