"""Check the FastAPI CLI entry point without connecting to PostgreSQL."""

import logging
import os
from base64 import b64encode
from json import dumps
from runpy import run_path
from unittest.mock import patch

import pytest
from fastapi import FastAPI

from scripts.check_stories import ROOT

SERVER_ENV = {
    "PROZESSWERK_SESSION_SIGNING_KEY": "test-only-" * 4,
    "PROZESSWERK_LOCALAUTH_ENABLED": "true",
    "PROZESSWERK_LOCALAUTH_LIMITS": '{"per_username":3,"per_ip":5,"window":"PT1M"}',
}
DATABASE_URL = "postgresql+psycopg://test@example.org/test"


def test_fastapi_cli_entry_point(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    logger = logging.getLogger("uvicorn.access")
    monkeypatch.setattr(logger, "filters", [])
    monkeypatch.setattr(logger, "propagate", True)
    with (
        caplog.at_level(logging.INFO, logger=logger.name),
        patch.dict(
            os.environ,
            SERVER_ENV
            | {
                "PROZESSWERK_DATABASE_URL": DATABASE_URL,
                # Without a ring, the startup warning would be a second message.
                "PROZESSWERK_WEBHOOKS_ACTIVE_KEY": "test",
                "PROZESSWERK_WEBHOOKS_KEYS": dumps(
                    {"test": b64encode(b"a" * 32).decode()}
                ),
            },
            clear=True,
        ),
    ):
        logger.info("access-log probe before import")
        app = run_path(str(ROOT / "app.py"))["app"]
        logger.info("access-log probe after import")
    assert isinstance(app, FastAPI)
    assert "/healthz" in app.openapi()["paths"]
    assert caplog.messages == ["access-log probe before import"]


def test_fastapi_cli_explains_missing_database_settings() -> None:
    with (
        patch.dict(os.environ, SERVER_ENV, clear=True),
        pytest.raises(SystemExit) as exc,
    ):
        run_path(str(ROOT / "app.py"))
    assert str(exc.value).splitlines() == [
        "Missing server setting. Set PROZESSWERK_DB_NAME.",
        "Missing server setting. Set PROZESSWERK_DB_RUNTIME_PASSWORD.",
    ]


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        (
            {"PROZESSWERK_SESSION_SIGNING_KEY": "secret"},
            "Invalid server setting. Check PROZESSWERK_SESSION_SIGNING_KEY.",
        ),
        (
            {"PROZESSWERK_BROWSER_ORIGINS": "https://ui.example.org"},
            "Cannot read server settings. Check the format of your PROZESSWERK_ environment variables.",
        ),
        (
            {
                "PROZESSWERK_LOCALAUTH_LIMITS": '{"per_username":0,"per_ip":5,"window":"PT1M"}'
            },
            "Invalid server setting. Check PROZESSWERK_LOCALAUTH_LIMITS.",
        ),
        (
            {"PROZESSWERK_SESSION_TTL": "0"},
            "Invalid server setting. Check PROZESSWERK_SESSION_TTL.",
        ),
        (
            {
                "PROZESSWERK_OIDC_ACTIVE_KEY": "test",
                "PROZESSWERK_OIDC_KEYS": '{"test":"not-base64!"}',
                "PROZESSWERK_OIDC_ISSUER": "https://id.example.org",
                "PROZESSWERK_OIDC_CLIENT_ID": "test",
                "PROZESSWERK_OIDC_CLIENT_SECRET": "test-only",
            },
            (
                "Check PROZESSWERK_OIDC_ACTIVE_KEY and PROZESSWERK_OIDC_KEYS. "
                "With several keys, name the active one. Each encryption key must be valid base64 "
                "and decode to exactly 32 bytes."
            ),
        ),
        (
            {
                "PROZESSWERK_OIDC_ACTIVE_KEY": "test",
                "PROZESSWERK_OIDC_KEYS": dumps({"test": b64encode(b"a" * 32).decode()}),
                "PROZESSWERK_OIDC_ISSUER": "https://id.example.org",
                "PROZESSWERK_OIDC_CLIENT_SECRET": "test-only",
            },
            "Missing server setting. Set PROZESSWERK_OIDC_CLIENT_ID.",
        ),
        (
            {"PROZESSWERK_LOCALAUTH_LIMITS": '{"per_ipp":5}'},
            "Invalid server setting. Check PROZESSWERK_LOCALAUTH_LIMITS.",
        ),
        (
            {"PROZESSWERK_WEBHOOKS_ACTIVE_KEY": "only-half"},
            (
                "Check PROZESSWERK_WEBHOOKS_ACTIVE_KEY and PROZESSWERK_WEBHOOKS_KEYS. "
                "With several keys, name the active one. Each encryption key must be valid base64 "
                "and decode to exactly 32 bytes."
            ),
        ),
        (
            {"PROZESSWERK_OIDC_KEYS": "not-json"},
            "Cannot read server settings. Check the format of your PROZESSWERK_ environment variables.",
        ),
        (
            {
                "PROZESSWERK_WEBHOOKS_ACTIVE_KEY": "gone",
                "PROZESSWERK_WEBHOOKS_KEYS": '{"new":"not-base64!"}',
            },
            (
                "Check PROZESSWERK_WEBHOOKS_ACTIVE_KEY and PROZESSWERK_WEBHOOKS_KEYS. "
                "With several keys, name the active one. Each encryption key must be valid base64 "
                "and decode to exactly 32 bytes."
            ),
        ),
    ],
)
def test_fastapi_cli_reports_errors_without_values(
    settings: dict[str, str], message: str
) -> None:
    with (
        patch.dict(os.environ, SERVER_ENV | settings, clear=True),
        pytest.raises(SystemExit) as exc,
    ):
        run_path(str(ROOT / "app.py"))
    assert str(exc.value) == message


def test_fastapi_cli_explains_missing_signing_key() -> None:
    with patch.dict(os.environ, clear=True), pytest.raises(SystemExit) as exc:
        run_path(str(ROOT / "app.py"))
    assert str(exc.value) == (
        "Missing server setting. Set PROZESSWERK_SESSION_SIGNING_KEY."
    )


def test_fastapi_cli_explains_missing_login_method() -> None:
    settings = {
        "PROZESSWERK_SESSION_SIGNING_KEY": "test-only-" * 4,
        "PROZESSWERK_DATABASE_URL": DATABASE_URL,
    }
    with patch.dict(os.environ, settings, clear=True), pytest.raises(SystemExit) as exc:
        run_path(str(ROOT / "app.py"))
    assert str(exc.value) == (
        "Nobody can sign in. Set PROZESSWERK_LOCALAUTH_ENABLED=true, or configure OIDC."
    )


# Routes a browser or CLI reaches before it holds an engine token.
_PUBLIC = {
    "/api/v1/auth/login",
    "/api/v1/auth/callback",
    "/api/v1/auth/cli/device",
    "/api/v1/auth/methods",
}


def test_errors_are_declared_as_problems() -> None:
    with patch.dict(
        os.environ,
        SERVER_ENV | {"PROZESSWERK_DATABASE_URL": DATABASE_URL},
        clear=True,
    ):
        app = run_path(str(ROOT / "app.py"))["app"]
    for path, operations in app.openapi()["paths"].items():
        if not path.startswith("/api/v1/"):
            continue
        for method, operation in operations.items():
            responses = operation["responses"]
            if path not in _PUBLIC:
                assert "401" in responses, (method, path)
            for status, response in responses.items():
                if int(status) >= 400:
                    assert list(response["content"]) == ["application/problem+json"], (
                        method,
                        path,
                        status,
                    )


def test_engine_logs_follow_uvicorn_level() -> None:
    root = logging.getLogger()
    uvicorn_error = logging.getLogger("uvicorn.error")
    saved = root.level
    uvicorn_error.setLevel(logging.WARNING)
    try:
        with patch.dict(
            os.environ,
            SERVER_ENV | {"PROZESSWERK_DATABASE_URL": DATABASE_URL},
            clear=True,
        ):
            run_path(str(ROOT / "app.py"))
        assert root.level == logging.WARNING
    finally:
        uvicorn_error.setLevel(logging.NOTSET)
        root.setLevel(saved)


def test_uvicorn_and_idp_info_lines_are_hidden(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with patch.dict(
        os.environ,
        SERVER_ENV | {"PROZESSWERK_DATABASE_URL": DATABASE_URL},
        clear=True,
    ):
        run_path(str(ROOT / "app.py"))
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    caplog.clear()
    logging.getLogger("httpx2").info(
        'HTTP Request: POST %s "HTTP/1.1 200 OK"', DATABASE_URL
    )
    logging.getLogger("uvicorn.error").info(
        '%s - "WebSocket %s" [accepted]', "192.0.2.1", "/ws"
    )
    logging.getLogger("uvicorn.error").info("Started server process [%d]", 1)
    logging.getLogger("uvicorn.error").info("connection open")
    assert caplog.messages == ["Started server process [1]"]


def test_websocket_connection_open_is_debug(caplog: pytest.LogCaptureFixture) -> None:
    with patch.dict(
        os.environ,
        SERVER_ENV | {"PROZESSWERK_DATABASE_URL": DATABASE_URL},
        clear=True,
    ):
        run_path(str(ROOT / "app.py"))
    caplog.set_level(logging.DEBUG, logger="uvicorn.error")
    caplog.clear()
    logging.getLogger("uvicorn.error").info("connection open")
    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [
        ("DEBUG", "connection open")
    ]
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    caplog.clear()
    logging.getLogger("uvicorn.error").info("connection open")
    assert caplog.messages == []
