"""The database address from its parts, and the driver check before a connection."""

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import ArgumentError

from prozesswerk.db.engine import database_engine, reader_url, runtime_url


@pytest.fixture
def parts(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Set the least that the engine needs."""
    monkeypatch.setenv("PROZESSWERK_DB_NAME", "work")
    monkeypatch.setenv("PROZESSWERK_DB_RUNTIME_PASSWORD", "p@ss/word")
    return monkeypatch


@pytest.mark.parametrize("missing", ["DB_NAME", "DB_RUNTIME_PASSWORD"])
def test_name_and_password_are_required(
    parts: pytest.MonkeyPatch, missing: str
) -> None:
    parts.delenv(f"PROZESSWERK_{missing}")
    with pytest.raises(ValidationError, match=missing.lower()):
        database_engine()


def test_defaults_name_this_machine(parts: pytest.MonkeyPatch) -> None:
    parts.setenv("PROZESSWERK_DB_HOST", "")
    url = runtime_url()
    assert (url.host, url.port, url.database) == ("127.0.0.1", 5432, "work")
    assert (url.username, url.password) == ("runtime", "p@ss/word")
    assert not url.query
    assert reader_url() is None


@pytest.mark.parametrize(
    ("host", "port"), [("db.example.org", 6000), ("db.example.org:7000", 7000)]
)
def test_host_port_and_options_apply_to_both_logins(
    parts: pytest.MonkeyPatch, host: str, port: int
) -> None:
    parts.setenv("PROZESSWERK_DB_HOST", host)
    parts.setenv("PROZESSWERK_DB_PORT", "6000")
    parts.setenv("PROZESSWERK_DB_OPTIONS", "?sslmode=require")
    parts.setenv("PROZESSWERK_DB_READER_PASSWORD", "reader-secret")
    reader = reader_url()
    assert reader is not None
    assert (reader.username, reader.password) == ("reader", "reader-secret")
    for url in (runtime_url(), reader):
        assert (url.host, url.port) == ("db.example.org", port)
        assert url.database == "work"
        assert url.query == {"sslmode": "require"}


def test_complete_urls_win(parts: pytest.MonkeyPatch) -> None:
    base = "postgresql+psycopg://{}:x@db.example.org/other"
    parts.setenv("PROZESSWERK_DATABASE_URL", base.format("operator"))
    parts.setenv("PROZESSWERK_DB_READER_PASSWORD", "reader-secret")
    assert runtime_url().username == "operator"
    reader = reader_url()
    assert reader is not None
    assert (reader.username, reader.database) == ("reader", "other")
    parts.setenv("PROZESSWERK_DATA_DATABASE_URL", base.format("data"))
    reader = reader_url()
    assert reader is not None
    assert reader.username == "data"


def test_wrong_driver_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROZESSWERK_DATABASE_URL", "sqlite://")
    with pytest.raises(ArgumentError, match="invalid_database_driver"):
        database_engine()
