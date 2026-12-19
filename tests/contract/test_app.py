"""Check the FastAPI CLI entry point without connecting to PostgreSQL."""

import logging
from runpy import run_path

import pytest
from fastapi import FastAPI

from scripts.check_stories import ROOT


def test_fastapi_cli_entry_point(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("PROZESSWERK_SESSION__SESSION_TTL", raising=False)
    for key, value in {
        "DATABASE_URL": "postgresql+psycopg://test@example.org/test",
        "SESSION__SIGNING_KEY": "test-only-" * 4,
        "AUTH__LOCAL_ENABLED": "true",
        "AUTH__LIMITS": '{"per_username":3,"per_ip":5,"window":"PT1M"}',
        "FEDERATION": "null",
    }.items():
        monkeypatch.setenv(f"PROZESSWERK_{key}", value)
    logger = logging.getLogger("uvicorn.access")
    monkeypatch.setattr(logger, "filters", [])
    monkeypatch.setattr(logger, "propagate", True)
    with caplog.at_level(logging.INFO, logger=logger.name):
        logger.info("access-log probe before import")
        app = run_path(str(ROOT / "app.py"))["app"]
        logger.info("access-log probe after import")
    assert isinstance(app, FastAPI)
    assert "/healthz" in app.openapi()["paths"]
    assert caplog.messages == ["access-log probe before import"]
