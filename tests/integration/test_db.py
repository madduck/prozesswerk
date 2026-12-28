"""Exercise the development database script against a migrated database."""

import asyncio
from secrets import token_hex

import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.auth.bootstrap import AdministratorExists
from prozesswerk.db.definitions import Definition
from prozesswerk.db.identity import User
from prozesswerk.db.runs import Run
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
    asyncio.run(db.examples(password))
    with Session(app_database) as db_session:
        assert len(db_session.exec(select(User)).all()) == 8
        assert sorted(db_session.exec(select(Definition.name)).all()) == [
            "assign_work",
            "committee_decision",
            "expense_claim",
            "finance_approval",
            "proposal_review",
            "team_signoff",
        ]
        assert len(db_session.exec(select(Run)).all()) == 4
