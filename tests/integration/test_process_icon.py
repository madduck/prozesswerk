"""A deployed version returns the icon its process declares (ADR-0121)."""

from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest
from sqlmodel import Session

from prozesswerk.db.identity import Group, GroupMembership, Identity, Source, User
from prozesswerk.processes.deployment import deploy, show

_AT = datetime(2026, 12, 25, tzinfo=UTC)
_TTL = timedelta(hours=1)
_XML = """<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
  xmlns:pw="https://prozesswerk.example/ns">
  <process id="draft" name="Draft">
    <extensionElements>
      <pw:participants><pw:participant name="author" person="jane"/></pw:participants>
      <pw:startRule kind="person" ref="author"/>
      {extension}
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


def _bundle(extension: str) -> bytes:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", _XML.format(extension=extension).encode())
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


@pytest.mark.story("US-DES-11")
def test_deployed_version_returns_its_icon(
    session: Session, designer: Identity
) -> None:
    raw = _bundle('<pw:icon name="clipboard-check"/>')
    view = deploy(session, designer.user_id, raw, uuid4(), _AT, _TTL)
    assert view.icon == "clipboard-check"
    assert show(session, view.id).icon == "clipboard-check"


@pytest.mark.story("US-DES-11")
def test_version_without_an_icon_returns_null(
    session: Session, designer: Identity
) -> None:
    view = deploy(session, designer.user_id, _bundle(""), uuid4(), _AT, _TTL)
    assert view.icon is None
