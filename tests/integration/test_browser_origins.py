"""Exercise browser trust boundaries without opening a database connection."""

from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine

from prozesswerk.api import create_app
from prozesswerk.config.auth import AuthConfig
from prozesswerk.config.dev import ALLOW_HTTP_LOCALHOST

from .test_api import AUTH, NOW, SESSIONS

UI = "https://ui.example.org:8443"
LOGIN = "/api/v1/auth/login"
PREFLIGHT = {
    "Origin": UI,
    "Access-Control-Request-Method": "POST",
    "Access-Control-Request-Headers": "Content-Type, Idempotency-Key, X-Prozesswerk-Request, X-Prozesswerk-Session, Authorization",
}


@pytest.mark.parametrize(
    "origin",
    [
        "null",
        "*",
        "https://*.example.org",
        "http://ui.example.org",
        UI + "/",
        UI + "?",
        UI + "#",
        "https://user@ui.example.org",
        "https://ui.example.org:65536",
        "https://ui.example.org:443",
        "https://.example.org",
        "http://127.0.0.1",
        "http://127.0.0.1:5173",
        "http://localhost.example.org",
        "http://localhost.",
        "http://localhost/",
        "http://localhost:65536",
        "http://user@localhost",
    ],
)
def test_t36_invalid_origin(origin: str) -> None:
    with pytest.raises(ValidationError):
        AuthConfig(browser_origins=frozenset({origin}))


def test_local_http_origins_need_the_dev_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    origins = frozenset({"http://localhost", "http://localhost:5173"})
    with pytest.raises(ValidationError, match="invalid_browser_origin"):
        AuthConfig(browser_origins=origins)
    monkeypatch.setenv(ALLOW_HTTP_LOCALHOST, "1")
    AuthConfig(browser_origins=origins)


@pytest.mark.parametrize(
    "origin",
    [
        "http://127.0.0.1",
        "http://127.0.0.1:5173",
        "http://localhost.example.org",
        "http://localhost.",
        "http://localhost/",
        "http://localhost:65536",
        "http://user@localhost",
    ],
)
def test_dev_flag_keeps_other_http_origins_refused(
    monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    monkeypatch.setenv(ALLOW_HTTP_LOCALHOST, "yes")
    with pytest.raises(ValidationError):
        AuthConfig(browser_origins=frozenset({origin}))


def test_local_http_origin_refused_at_runtime_without_flag() -> None:
    local = "http://localhost:5173"
    auth = AUTH.model_copy(update={"browser_origins": frozenset({local})})
    client = TestClient(
        create_app(Mock(spec=Engine), auth, SESSIONS, clock=lambda: NOW)
    )
    preflight = client.options(
        "/api/v1/auth/local/login", headers={**PREFLIGHT, "Origin": local}
    )
    assert "access-control-allow-origin" not in preflight.headers
    assert client.get(LOGIN, params={"return_to": local + "/tasks"}).status_code == 400


def test_local_http_origin_cors_and_return_to(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ALLOW_HTTP_LOCALHOST, "on")
    local = "http://localhost:5173"
    auth = AuthConfig(
        local_enabled=True, limits=AUTH.limits, browser_origins=frozenset({local})
    )
    client = TestClient(
        create_app(Mock(spec=Engine), auth, SESSIONS, clock=lambda: NOW)
    )
    path = "/api/v1/auth/local/login"
    preflight = client.options(path, headers={**PREFLIGHT, "Origin": local})
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == local
    for origin in ("http://localhost", "http://127.0.0.1:5173"):
        denied = client.options(path, headers={**PREFLIGHT, "Origin": origin})
        assert "access-control-allow-origin" not in denied.headers
    assert client.get(LOGIN, params={"return_to": local + "/tasks"}).status_code == 200
    for target in ("http://localhost/tasks", "http://127.0.0.1:5173/tasks"):
        assert client.get(LOGIN, params={"return_to": target}).status_code == 400


def test_loopback_ip_origin_rejected_even_when_listed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(ALLOW_HTTP_LOCALHOST, "on")
    ip = "http://127.0.0.1:5173"
    auth = AUTH.model_copy(
        update={"browser_origins": frozenset({ip}), "websocket_origins": frozenset()}
    )
    client = TestClient(
        create_app(Mock(spec=Engine), auth, SESSIONS, clock=lambda: NOW)
    )
    preflight = client.options(
        "/api/v1/auth/local/login", headers={**PREFLIGHT, "Origin": ip}
    )
    assert "access-control-allow-origin" not in preflight.headers
    assert client.get(LOGIN, params={"return_to": ip + "/"}).status_code == 400


def test_socket_only_does_not_grant_browser_access() -> None:
    auth = AUTH.model_copy(update={"websocket_origins": frozenset({UI})})
    client = TestClient(
        create_app(Mock(spec=Engine), auth, SESSIONS, clock=lambda: NOW)
    )
    assert client.options(LOGIN, headers=PREFLIGHT).status_code == 405
    assert client.get(LOGIN, params={"return_to": UI + "/"}).status_code == 400


def test_t35_t36_credentialed_cors() -> None:
    auth = AuthConfig(
        local_enabled=True, limits=AUTH.limits, browser_origins=frozenset({UI})
    )
    app = create_app(Mock(spec=Engine), auth, SESSIONS, clock=lambda: NOW)
    assert app.state.authentication.origins == {UI}
    client = TestClient(app)
    path = "/api/v1/auth/local/login"
    preflight = client.options(path, headers=PREFLIGHT)
    assert preflight.status_code == 200
    assert set(preflight.headers["access-control-allow-methods"].split(", ")) == {
        "GET",
        "POST",
        "PUT",
        "PATCH",
        "DELETE",
    }
    post = client.post(path, headers={"Origin": UI})
    assert post.status_code == 403
    for response in (post, preflight):
        assert response.headers["access-control-allow-origin"] == UI
        assert response.headers["access-control-allow-credentials"] == "true"
        assert "Origin" in response.headers["vary"]
    for key, value in [("Method", "TRACE"), ("Headers", "X-Other")]:
        assert (
            client.options(
                path, headers={**PREFLIGHT, f"Access-Control-Request-{key}": value}
            ).status_code
            == 400
        )
    for origin in (
        "null",
        UI + ".example.org",
        "https://ui.example.org",
        "https://other.example.org",
    ):
        for response in (
            client.options(path, headers={**PREFLIGHT, "Origin": origin}),
            client.get(LOGIN, headers={"Origin": origin}),
        ):
            assert not any(
                key.startswith("access-control-") for key in response.headers
            )
    assert (
        "access-control-allow-origin"
        not in client.get("/healthz", headers={"Origin": UI}).headers
    )
    assert (
        "access-control-allow-origin"
        not in client.get(LOGIN, headers=[("origin", UI), ("origin", UI)]).headers
    )


def test_t37_return_targets() -> None:
    auth = AuthConfig(
        local_enabled=True, limits=AUTH.limits, browser_origins=frozenset({UI})
    )
    client = TestClient(
        create_app(Mock(spec=Engine), auth, SESSIONS, clock=lambda: NOW)
    )
    for target in ("/tasks", UI, UI + "/tasks?tab=mine#one", UI + "?view=all"):
        response = client.get(LOGIN, params={"return_to": target})
        assert response.status_code == 200
        assert f'data-target="{target}"' in response.text
    for target in (
        "tasks",
        "//evil",
        "https://user@ui.example.org:8443/",
        UI + "@other.example.org/",
        UI + "//evil",
        UI + "/%2fevil",
        UI + "/%5cevil",
        UI + "/%0a",
        "https://ui.example.org.example.org:8443/",
        "https://ui.example.org:8443\t/",
        "https://[bad/",
    ):
        for name in ("return_to", "failure_to"):
            assert client.get(LOGIN, params={name: target}).status_code == 400
