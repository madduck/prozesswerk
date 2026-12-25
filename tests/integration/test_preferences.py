"""An account holder’s own language and interface settings."""

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import httpx2
import pytest
from sqlalchemy import Engine
from sqlmodel import Session

from prozesswerk.api.problems import problem_type
from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.auth.preferences import MAX_BYTES, MAX_CLIENTS, change_preferences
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


WERKBANK = "/preferences/werkbank"


@pytest.mark.story("US-AUTH-11")
def test_changes_merge_by_top_level_key(call: Call) -> None:
    assert call("jane", "GET", WERKBANK).json() == {}
    first = {"theme": "dark", "columns": {"runs": ["name", None]}}
    assert call("jane", "PATCH", WERKBANK, json=first).json() == first
    changes = {"theme": None, "columns": {"tasks": []}, "toast": 5}
    merged = {"columns": {"tasks": []}, "toast": 5}
    response = call("jane", "PATCH", WERKBANK, json=changes)
    assert (response.status_code, response.json()) == (200, merged)
    read = call("jane", "GET", WERKBANK)
    assert read.json() == merged
    assert read.headers["cache-control"] == "no-store"


@pytest.mark.story("US-AUTH-11")
def test_settings_are_separate_per_person_and_interface(call: Call) -> None:
    call("jane", "PATCH", WERKBANK, json={"theme": "dark"})
    assert call("joe", "GET", WERKBANK).json() == {}
    assert call("jane", "GET", "/preferences/mobile").json() == {}


@pytest.mark.story("US-AUTH-11")
def test_limits_refuse_the_change_and_keep_the_old_settings(call: Call) -> None:
    def refused(path: str, body: dict[str, object]) -> bool:
        response = call("jane", "PATCH", path, json=body)
        return (response.status_code, response.json()["type"]) == (
            422,
            problem_type("preferences_limit"),
        )

    fits = {"a": "ü" * ((MAX_BYTES - len('{"a": ""}')) // 2)}
    assert call("jane", "PATCH", WERKBANK, json=fits).status_code == 200
    assert refused(WERKBANK, {"b": 1})
    assert call("jane", "GET", WERKBANK).json() == fits
    for number in range(MAX_CLIENTS - 1):
        path = f"/preferences/ui-{number}"
        assert call("jane", "PATCH", path, json={"a": 1}).status_code == 200
    assert refused("/preferences/extra", {"a": 1})
    # Removing the last key frees the place for another interface.
    assert call("jane", "PATCH", WERKBANK, json={"a": None}).json() == {}
    assert call("jane", "PATCH", WERKBANK, json={"a": None}).json() == {}
    assert call("jane", "PATCH", "/preferences/extra", json={"a": 1}).is_success


@pytest.mark.story("US-AUTH-11")
@pytest.mark.parametrize(
    "content",
    [
        "[1]",
        "null",
        '{"a": NaN}',
        '{"a": 1e999}',
        r'{"a": "\ud800"}',
        r'{"a\u0000": 1}',
    ],
)
def test_only_storable_objects_are_accepted(call: Call, content: str) -> None:
    headers = {"Content-Type": "application/json"}
    token = call("jane", "GET").request.headers["Authorization"]
    response = call(
        "jane",
        "PATCH",
        WERKBANK,
        content=content,
        headers={**HEADERS, **headers, "Authorization": token},
    )
    assert response.status_code == 422


@pytest.mark.story("US-AUTH-11")
def test_settings_need_an_account_a_header_and_a_plain_name(call: Call) -> None:
    body = {"theme": "dark"}
    assert call("nobody", "PATCH", WERKBANK, json=body).status_code == 401
    assert call("jane", "GET", WERKBANK, headers={}).status_code == 401
    # The cross-site check runs before authentication (T-11).
    assert call("jane", "PATCH", WERKBANK, json=body, headers={}).status_code == 403
    for name in ("Werkbank", "a_b", "1a", "a" * 64):
        assert call("jane", "GET", f"/preferences/{name}").status_code == 422


@pytest.mark.story("US-AUTH-11")
def test_concurrent_changes_keep_every_key(
    app_database: Engine, people: dict[str, UUID], call: Call
) -> None:
    def change(number: int) -> None:
        with Session(app_database) as db, db.begin():
            change_preferences(db, people["jane"], "werkbank", {f"k{number}": number})

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(change, range(12)))
    assert call("jane", "GET", WERKBANK).json() == {f"k{n}": n for n in range(12)}
