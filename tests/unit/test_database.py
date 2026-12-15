"""Reject non-PostgreSQL connection settings before opening a database."""

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import ArgumentError

from prozesswerk.db.engine import database_engine


def test_database_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PROZESSWERK_DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        database_engine()


def test_wrong_driver_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROZESSWERK_DATABASE_URL", "sqlite://")
    with pytest.raises(ArgumentError, match="invalid_database_driver"):
        database_engine()
