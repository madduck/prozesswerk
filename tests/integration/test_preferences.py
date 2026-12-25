"""An account holder’s own language: storage, validation and isolation."""

import asyncio
from collections.abc import Callable
from uuid import UUID, uuid4

import httpx2
import pytest
from sqlalchemy import Engine
from sqlmodel import Session

from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.auth.tokens import issue_access
from prozesswerk.db.identity import User

from .test_api import CREDS, HEADERS, NOW, SESSIONS, _transport

Call = Callable[..., httpx2.Response]


@pytest.fixture
def people(app_database: Engine) -> dict[str, UUID]:
    """An administrator and a member, plus an ID that has no account."""
    with Session(app_database) as db, db.begin():
        jane = bootstrap(db, "jane", CREDS["password"], at=NOW)
        joe = User(display_name="joe")
        db.add(joe)
        db.flush()
        return {"jane": jane, "joe": joe.id, "nobody": uuid4()}


@pytest.fixture
def call(app_database: Engine, people: dict[str, UUID]) -> Call:
    """Send one request below ``/auth/me`` as a named person."""

    def send(
        person: str, method: str, path: str = "", **kwargs: object
    ) -> httpx2.Response:
        token = issue_access(SESSIONS, people[person], uuid4(), at=NOW)
        headers = {"Authorization": f"Bearer {token}", **HEADERS}

        async def request() -> httpx2.Response:
            async with httpx2.AsyncClient(
                transport=_transport(app_database), base_url="https://example.org"
            ) as http:
                return await http.request(
                    method, f"/api/v1/auth/me{path}", **{"headers": headers, **kwargs}
                )

        return asyncio.run(request())

    return send


@pytest.mark.story("US-AUTH-10")
def test_locale_belongs_to_the_caller_and_can_be_cleared(call: Call) -> None:
    assert call("jane", "GET").json()["locale"] is None
    for tag in ("de", "de-CH", "zh-Hant-TW", "es-419"):
        assert call("jane", "PUT", "/locale", json={"locale": tag}).status_code == 204
        assert call("jane", "GET").json()["locale"] == tag
    assert call("joe", "GET").json()["locale"] is None
    assert call("jane", "PUT", "/locale", json={"locale": None}).status_code == 204
    assert call("jane", "GET").json()["locale"] is None


@pytest.mark.story("US-AUTH-10")
@pytest.mark.parametrize(
    "body",
    [
        {},
        {"locale": ""},
        {"locale": "DE"},
        {"locale": "de_CH"},
        {"locale": "de-ch"},
        {"locale": "de\n"},
        {"locale": "german"},
        {"locale": 1},
        {"locale": "de", "user_id": "other"},
    ],
)
def test_locale_must_be_a_language_tag(call: Call, body: dict[str, object]) -> None:
    assert call("jane", "PUT", "/locale", json=body).status_code == 422
    assert call("jane", "GET").json()["locale"] is None


@pytest.mark.story("US-AUTH-10")
def test_locale_needs_an_account_and_the_request_header(call: Call) -> None:
    body = {"locale": "de"}
    assert call("nobody", "PUT", "/locale", json=body).status_code == 401
    assert call("jane", "PUT", "/locale", json=body, headers={}).status_code == 403
    assert call("jane", "PUT", "/locale", json=body, headers=HEADERS).status_code == 401
