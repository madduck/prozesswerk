"""Check deployed bundles and runtime access to immutable records."""

from datetime import UTC, datetime
from hashlib import sha256

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from prozesswerk.db.definitions import (
    Definition,
    DefinitionAsset,
    DefinitionParticipant,
    DefinitionStartRule,
)
from prozesswerk.db.identity import User


@pytest.fixture
def definition(session: Session) -> Definition:
    """Store a version with its deployer."""
    user = User(display_name="Designer")
    session.add(user)
    session.flush()
    row = Definition(
        name="team-signoff",
        version=1,
        bundle_hash="a" * 64,
        deployed_by=user.id,
        deployed_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    session.add(row)
    session.flush()
    return row


def test_bundle(session: Session, definition: Definition) -> None:
    key = definition.id
    content = b"\x00\xff"
    actor = DefinitionParticipant(
        definition_id=key, name="reviewer", kind="person", ref=definition.deployed_by
    )
    asset = DefinitionAsset(
        definition_id=key,
        path="assets/logo",
        sha256=sha256(content).hexdigest(),
        content=content,
    )
    rule = DefinitionStartRule(definition_id=key, kind="any_authenticated")
    session.add_all([actor, asset, rule])
    session.flush()
    session.expire_all()
    assert actor.ref == definition.deployed_by
    assert asset.content == content
    assert rule.ref is None
    with pytest.raises(IntegrityError), session.begin_nested():
        session.add(DefinitionStartRule(definition_id=key, kind="any_authenticated"))
        session.flush()


@pytest.mark.parametrize(
    "kind,ref", [("person", None), ("group", None), ("any_authenticated", "team")]
)
def test_invalid_rule(
    session: Session, definition: Definition, kind: str, ref: str | None
) -> None:
    with pytest.raises(IntegrityError), session.begin_nested():
        session.add(
            DefinitionStartRule(definition_id=definition.id, kind=kind, ref=ref)
        )
        session.flush()


@pytest.mark.parametrize(
    "table",
    [
        "definition",
        "definition_participant",
        "definition_start_rule",
        "definition_file",
    ],
)
def test_runtime_grants(session: Session, table: str) -> None:
    for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
        granted = (
            session.connection()
            .exec_driver_sql(
                "SELECT has_table_privilege('prozesswerk_app', %s, %s)",
                (table, privilege),
            )
            .scalar_one()
        )
        assert granted == (privilege in {"SELECT", "INSERT"})
