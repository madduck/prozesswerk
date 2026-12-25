"""Deployment stores declared webhooks with their version (ADR-0093, ADR-0049)."""

from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from prozesswerk.db.definitions import DefinitionDeclaredWebhook
from prozesswerk.db.identity import Group, GroupMembership, Identity, Source, User
from prozesswerk.processes.deployment import deploy

_AT = datetime(2026, 12, 22, tzinfo=UTC)
_TTL = timedelta(hours=1)
_XML = b"""<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
  xmlns:pw="https://prozesswerk.example/ns">
  <process id="draft" name="Draft">
    <extensionElements>
      <pw:participants><pw:participant name="author" person="jane"/></pw:participants>
      <pw:startRule kind="person" ref="author"/>
      <pw:webhook name="finance" events="RunStarted TaskSubmitted"/>
    </extensionElements>
    <startEvent id="start"/>
    <sequenceFlow id="a" sourceRef="start" targetRef="write"/>
    <userTask id="write"><extensionElements>
      <pw:actor source="participant" ref="author"/>
    </extensionElements></userTask>
    <sequenceFlow id="b" sourceRef="write" targetRef="end"/>
    <endEvent id="end"/>
  </process>
</definitions>"""


def _bundle(xml: bytes) -> bytes:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", xml)
    return data.getvalue()


@pytest.fixture
def designer(session: Session) -> Identity:
    group = Group(name="Designers")
    user = User(display_name="Jane")
    session.add_all([group, user])
    session.flush()
    session.add(
        GroupMembership(user_id=user.id, group_id=group.id, source=Source.local)
    )
    identity = Identity(provider="local", subject="jane", user_id=user.id)
    session.add(identity)
    session.flush()
    return identity


def test_deploy_records_declared_webhooks_per_version(
    session: Session, designer: Identity
) -> None:
    raw = _bundle(_XML.replace(b"TaskSubmitted", b"TaskSubmitted RunCancelled", 1))
    first = deploy(session, designer.user_id, raw, uuid4(), _AT, _TTL)
    rows = session.exec(
        select(DefinitionDeclaredWebhook).where(
            DefinitionDeclaredWebhook.definition_id == first.id
        )
    ).all()
    assert [(row.name, row.event_types) for row in rows] == [
        ("finance", ["RunStarted", "TaskSubmitted", "RunCancelled"])
    ]
    again = deploy(session, designer.user_id, raw, uuid4(), _AT, _TTL)
    assert again.id == first.id


@pytest.mark.parametrize(
    "events",
    [
        "ARRAY['RunCreated']",
        "ARRAY['RunStarted::write']",
        "ARRAY['StepCompleted::']",
        "ARRAY['StepCompleted::write', 'RunCreated']",
        "ARRAY[]::text[]",
    ],
)
def test_database_refuses_an_invalid_event_entry(
    session: Session, designer: Identity, events: str
) -> None:
    view = deploy(session, designer.user_id, _bundle(_XML), uuid4(), _AT, _TTL)
    with (
        pytest.raises(IntegrityError, match="definition_declared_webhook_events"),
        session.begin_nested(),
    ):
        session.exec(
            text(
                "INSERT INTO definition_declared_webhook "
                f"VALUES (:id, 'other', {events})"
            ).bindparams(id=view.id)
        )


def test_queue_tables_are_installed(session: Session) -> None:
    assert session.exec(text("SELECT to_regclass('pgqueuer')")).one() == ("pgqueuer",)


def test_webhook_migration_round_trip(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0029")
    command.upgrade(config, "0030")
    tables = {
        "definition_declared_webhook",
        "webhook_binding",
        "notification",
    }
    existing = set(
        connection.exec_driver_sql("SELECT tablename FROM pg_tables").scalars()
    )
    assert tables <= existing
    command.downgrade(config, "0029")
    existing = set(
        connection.exec_driver_sql("SELECT tablename FROM pg_tables").scalars()
    )
    assert not tables & existing
    assert (
        connection.exec_driver_sql("SELECT to_regnamespace('pgqueuer')").scalar()
        is None
    )
