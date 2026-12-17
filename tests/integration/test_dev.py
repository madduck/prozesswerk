"""Exercise the development installer against a migrated database."""

import asyncio
from secrets import token_hex

import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.auth.bootstrap import AdministratorExists
from prozesswerk.db.definitions import Definition
from prozesswerk.db.identity import User
from scripts.dev import seed


def test_seed(app_database: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """The example installs once, without duplicate accounts on retry."""
    password = token_hex(24)
    monkeypatch.setenv("PROZESSWERK_SESSION__SIGNING_KEY", token_hex(32))
    monkeypatch.setenv("PROZESSWERK_SESSION__SESSION_TTL", "P1D")
    monkeypatch.setenv("PROZESSWERK_AUTH__LOCAL_ENABLED", "true")
    monkeypatch.setenv(
        "PROZESSWERK_AUTH__LIMITS", '{"per_username":5,"per_ip":30,"window":"PT5M"}'
    )
    asyncio.run(seed(password))
    with pytest.raises(AdministratorExists):
        asyncio.run(seed(password))
    with Session(app_database) as db:
        assert len(db.exec(select(User)).all()) == 8
        assert len(db.exec(select(Definition)).all()) == 1
