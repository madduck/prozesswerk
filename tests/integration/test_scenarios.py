"""Populate the development installation with runs in several states."""

import asyncio
from secrets import token_hex

import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.db.runs import Activation, Run
from scripts import db, scenarios


@pytest.fixture
def seeded(app_database: Engine, monkeypatch: pytest.MonkeyPatch) -> str:
    """Install the team example and return the shared password."""
    password = token_hex(24)
    monkeypatch.setenv("PROZESSWERK_SESSION__SIGNING_KEY", token_hex(32))
    monkeypatch.setenv("PROZESSWERK_SESSION__SESSION_TTL", "P1D")
    monkeypatch.setenv("PROZESSWERK_AUTH__LOCAL_ENABLED", "true")
    monkeypatch.setenv(
        "PROZESSWERK_AUTH__LIMITS", '{"per_username":5,"per_ip":30,"window":"PT5M"}'
    )
    asyncio.run(db.users(password))
    asyncio.run(db.examples(password))
    return password


def test_populate_creates_runs_in_each_state_once(
    app_database: Engine, seeded: str
) -> None:
    """Four runs: waiting at draft, waiting at sign-off, half joined, completed."""
    assert asyncio.run(scenarios.populate(seeded)) is True
    assert asyncio.run(scenarios.populate(seeded)) is False
    with Session(app_database) as db:
        statuses = sorted(run.status for run in db.exec(select(Run)).all())
        open_steps = sorted(
            activation.step_id
            for activation in db.exec(
                select(Activation).where(Activation.status == "open")
            ).all()
        )
    assert statuses == ["completed", "running", "running", "running"]
    assert open_steps == ["alice_task", "draft", "signoff"]
