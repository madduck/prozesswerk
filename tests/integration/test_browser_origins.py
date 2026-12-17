"""Exercise browser trust boundaries without opening a database connection."""

from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine

from prozesswerk.api import create_app
from prozesswerk.config.auth import AuthConfig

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
    ],
)
def test_t36_invalid_origin(origin: str) -> None:
    with pytest.raises(ValidationError):
        AuthConfig(browser_origins=frozenset({origin}))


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
        "DELETE",
    }
    post = client.post(path, headers={"Origin": UI})
    assert post.status_code == 403
    for response in (post, preflight):
        assert response.headers["access-control-allow-origin"] == UI
        assert response.headers["access-control-allow-credentials"] == "true"
        assert "Origin" in response.headers["vary"]
    for key, value in [("Method", "PATCH"), ("Headers", "X-Other")]:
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
        assert client.get(LOGIN, params={"return_to": target}).status_code == 400
