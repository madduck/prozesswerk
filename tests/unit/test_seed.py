"""The seed script, without a database."""

import re
import sys

import pytest

from scripts import db


def test_seeding_refuses_another_machine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PROZESSWERK_DB_SEED_PASSWORD", "test-only")
    monkeypatch.setenv("PROZESSWERK_DB_RUNTIME_PASSWORD", "test-only")
    monkeypatch.setenv(
        "PROZESSWERK_DATABASE_URL", "postgresql+psycopg://runtime:x@db.example.org/p"
    )
    monkeypatch.setattr(sys, "argv", ["db", "seed"])
    with pytest.raises(SystemExit, match="another machine"):
        db.main()


def test_seeded_groups_and_accounts_cover_every_example() -> None:
    for path in db.EXAMPLES.glob("*/bundle/process.bpmn"):
        text = path.read_text("utf-8")
        participants = re.findall(
            r'<pw:participant [^>]*?(group|person)="([^"]+)"', text
        )
        assert participants
        for kind, name in participants:
            assert name in (db.GROUPS if kind == "group" else db.ACCOUNTS)
    assert set().union(*db.GROUPS.values()) <= set(db.ACCOUNTS)
