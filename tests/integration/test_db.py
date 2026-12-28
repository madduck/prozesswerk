"""Exercise the development database script against a migrated database."""

import asyncio
import os
import sys
from secrets import token_hex
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.auth.bootstrap import AdministratorExists
from prozesswerk.db.definitions import Definition
from prozesswerk.db.identity import User
from scripts import db


def test_seed(app_database: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """The example installs once, without duplicate accounts on retry."""
    password = token_hex(24)
    monkeypatch.setenv("PROZESSWERK_SESSION__SIGNING_KEY", token_hex(32))
    monkeypatch.setenv("PROZESSWERK_SESSION__SESSION_TTL", "P1D")
    monkeypatch.setenv("PROZESSWERK_AUTH__LOCAL_ENABLED", "true")
    monkeypatch.setenv(
        "PROZESSWERK_AUTH__LIMITS", '{"per_username":5,"per_ip":30,"window":"PT5M"}'
    )
    asyncio.run(db.seed(password))
    with pytest.raises(AdministratorExists):
        asyncio.run(db.seed(password))
    with Session(app_database) as db_session:
        assert len(db_session.exec(select(User)).all()) == 8
        assert len(db_session.exec(select(Definition)).all()) == 1


def test_unset_passwords_fall_back_and_warn(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Runtime and reader take the other's password, then the superuser's, then changeme."""
    for name in (
        "PROZESSWERK_DB_ADMIN_PASSWORD",
        "PROZESSWERK_DB_RUNTIME_PASSWORD",
        "PROZESSWERK_DB_READER_PASSWORD",
    ):
        monkeypatch.delenv(name, raising=False)

    monkeypatch.setenv("PROZESSWERK_DB_READER_PASSWORD", "reader-secret")
    env = db._environment()
    assert "runtime:reader-secret@" in env["PROZESSWERK_DATABASE_URL"]
    assert "reader:reader-secret@" in env["PROZESSWERK_DATA_DATABASE_URL"]
    assert (
        "WARNING: PROZESSWERK_DB_RUNTIME_PASSWORD is not set" in capsys.readouterr().err
    )

    monkeypatch.delenv("PROZESSWERK_DB_READER_PASSWORD")
    monkeypatch.setenv("PROZESSWERK_DB_ADMIN_PASSWORD", "superuser-secret")
    env = db._environment()
    assert "runtime:superuser-secret@" in env["PROZESSWERK_DATABASE_URL"]
    assert "reader:superuser-secret@" in env["PROZESSWERK_DATA_DATABASE_URL"]

    monkeypatch.delenv("PROZESSWERK_DB_ADMIN_PASSWORD")
    env = db._environment()
    assert "runtime:changeme@" in env["PROZESSWERK_DATABASE_URL"]
    assert "reader:changeme@" in env["PROZESSWERK_DATA_DATABASE_URL"]


def test_scenarios_use_the_seed_password(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Populate through the API with the seed password from the environment."""
    monkeypatch.setattr(os, "environ", {"PROZESSWERK_DB_SEED_PASSWORD": "seed-secret"})
    monkeypatch.setattr(sys, "argv", ["db", "scenarios"])
    populate = AsyncMock(return_value=True)
    monkeypatch.setattr(db, "populate", populate)

    db._main()

    populate.assert_awaited_once_with("seed-secret")
    assert capsys.readouterr().out == "Scenario runs created.\n"
