"""Exercise the shared dependency with real WebSocket upgrades."""

import asyncio
from datetime import timedelta
from typing import Annotated
from unittest.mock import Mock
from uuid import UUID

import pytest
from fastapi import Depends, FastAPI, WebSocket
from sqlalchemy import Engine
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedError, InvalidStatus

from prozesswerk.api import create_app
from prozesswerk.api.authentication import Authentication
from prozesswerk.auth.tokens import Access, issue_access
from prozesswerk.config.dev import ALLOW_HTTP_LOCALHOST

from .test_api import AUTH, NOW, SESSIONS
from .test_server import _serve


def test_handler_timeout_is_not_token_expiry() -> None:
    auth = Authentication(SESSIONS, lambda: NOW, frozenset())
    token = issue_access(SESSIONS, UUID(int=1), UUID(int=2), at=NOW)

    async def exercise() -> None:
        ws = WebSocket(
            {
                "type": "websocket",
                "query_string": b"",
                "headers": [(b"authorization", f"Bearer {token}".encode())],
            },
            receive=asyncio.Queue().get,
            send=asyncio.Queue().put,
        )
        dependency = auth.socket(ws)
        await anext(dependency)
        with pytest.raises(TimeoutError, match="handler"):
            await dependency.athrow(TimeoutError("handler"))

    asyncio.run(exercise())


def _probe_app(origins: frozenset[str]) -> FastAPI:
    app = create_app(
        Mock(spec=Engine),
        AUTH.model_copy(update={"websocket_origins": origins}),
        SESSIONS,
        clock=lambda: NOW,
    )

    @app.websocket("/probe")
    async def probe(
        ws: WebSocket,
        access: Annotated[Access, Depends(app.state.authentication.socket)],
    ) -> None:
        await ws.accept()
        await ws.send_text(str(access.user_id))
        await ws.receive()

    return app


@pytest.mark.parametrize(
    ("listed", "origin", "accepted"),
    [
        ({"http://localhost"}, "http://localhost", True),
        ({"http://localhost:5173"}, "http://localhost:5173", True),
        ({"http://localhost"}, "http://localhost:5173", False),
        ({"http://localhost:5173"}, "http://localhost", False),
        ({"http://localhost"}, "https://localhost", False),
        ({"http://127.0.0.1"}, "http://127.0.0.1", False),
        ({"http://example.org"}, "http://example.org", False),
        ({"http://localhost"}, "http://127.0.0.1", False),
    ],
)
def test_local_http_origin_socket(
    monkeypatch: pytest.MonkeyPatch, listed: set[str], origin: str, accepted: bool
) -> None:
    monkeypatch.setenv(ALLOW_HTTP_LOCALHOST, "1")
    app = _probe_app(frozenset(listed))
    uid = UUID(int=11)
    token = issue_access(SESSIONS, uid, UUID(int=7), at=NOW)
    cookie = {"Cookie": f"__Host-pw-access={token}"}

    async def exercise() -> None:
        async with _serve(app) as host:
            url = f"ws://{host}/probe"
            if accepted:
                async with connect(
                    url, origin=origin, additional_headers=cookie, proxy=None
                ) as ws:
                    assert await ws.recv() == str(uid)
            else:
                with pytest.raises(InvalidStatus) as refused:
                    await connect(
                        url, origin=origin, additional_headers=cookie, proxy=None
                    )
                assert refused.value.response.status_code == 403

    asyncio.run(exercise())


def test_local_http_origin_refused_without_dev_flag() -> None:
    app = _probe_app(frozenset({"http://localhost"}))
    token = issue_access(SESSIONS, UUID(int=11), UUID(int=7), at=NOW)
    cookie = {"Cookie": f"__Host-pw-access={token}"}

    async def exercise() -> None:
        async with _serve(app) as host:
            with pytest.raises(InvalidStatus) as refused:
                await connect(
                    f"ws://{host}/probe",
                    origin="http://localhost",
                    additional_headers=cookie,
                    proxy=None,
                )
            assert refused.value.response.status_code == 403

    asyncio.run(exercise())


def test_local_http_origin_keeps_query_and_origin_rules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(ALLOW_HTTP_LOCALHOST, "1")
    app = _probe_app(frozenset({"http://localhost"}))
    token = issue_access(SESSIONS, UUID(int=11), UUID(int=7), at=NOW)
    cookie = {"Cookie": f"__Host-pw-access={token}"}

    async def exercise() -> None:
        async with _serve(app) as host:
            url = f"ws://{host}/probe"
            with pytest.raises(InvalidStatus) as query:
                await connect(
                    url + "?token=x",
                    origin="http://localhost",
                    additional_headers=cookie,
                    proxy=None,
                )
            assert query.value.response.status_code == 403
            with pytest.raises(InvalidStatus) as missing:
                await connect(url, additional_headers=cookie, proxy=None)
            assert missing.value.response.status_code == 403

    asyncio.run(exercise())


def test_t12_websocket_auth(postgres: Engine) -> None:
    origin = "https://example.org"
    now = NOW
    app = create_app(
        postgres,
        AUTH.model_copy(update={"websocket_origins": frozenset({origin})}),
        SESSIONS,
        clock=lambda: now,
    )
    uid = UUID(int=11)
    token = issue_access(SESSIONS, uid, UUID(int=7), at=NOW)
    cookie = {"Cookie": f"__Host-pw-access={token}"}
    bearer = {"Authorization": f"Bearer {token}"}

    @app.websocket("/probe")
    async def probe(
        ws: WebSocket,
        access: Annotated[Access, Depends(app.state.authentication.socket)],
    ) -> None:
        await ws.accept()
        await ws.send_text(str(access.user_id))
        await ws.receive()

    async def exercise() -> None:
        nonlocal now
        async with _serve(app) as host:
            url = f"ws://{host}/probe"
            for headers in [
                cookie,
                {**cookie, "Origin": "null"},
                {**cookie, "Origin": "https://other.example.org"},
                {**cookie, "Origin": origin, "Authorization": "Bearer invalid"},
                {"Authorization": "Basic invalid"},
                {},
            ]:
                with pytest.raises(InvalidStatus) as refused:
                    await connect(url, additional_headers=headers, proxy=None)
                assert refused.value.response.status_code == 403
            with pytest.raises(InvalidStatus):
                await connect(
                    url + "?token=invalid", additional_headers=bearer, proxy=None
                )
            with pytest.raises(InvalidStatus):
                await connect(
                    url,
                    origin=origin,
                    additional_headers={**cookie, "Origin": origin},
                    proxy=None,
                )
            async with connect(url, additional_headers=bearer, proxy=None) as ws:
                assert await ws.recv() == str(uid)
            now = NOW + timedelta(minutes=5, milliseconds=-200)
            async with connect(
                url, origin=origin, additional_headers=cookie, proxy=None
            ) as ws:
                assert await ws.recv() == str(uid)
                with pytest.raises(ConnectionClosedError) as closed:
                    await asyncio.wait_for(ws.recv(), timeout=3)
                assert closed.value.rcvd.code == 4401
            now = NOW + timedelta(minutes=5)
            with pytest.raises(InvalidStatus):
                await connect(url, additional_headers=bearer, proxy=None)

    asyncio.run(exercise())
