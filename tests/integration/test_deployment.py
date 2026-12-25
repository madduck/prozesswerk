"""Check deployment, retries and reads of immutable definitions."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import pytest
from sqlmodel import Session, select

from prozesswerk.api.schemas import DefinitionView
from prozesswerk.auth.sessions import RequestConflict
from prozesswerk.db.audit import SystemEvent, SystemEventType
from prozesswerk.db.definitions import DefinitionAsset, DefinitionParticipant
from prozesswerk.db.identity import Group, GroupMembership, Identity, Source, User
from prozesswerk.processes.deployment import bundle_files, deploy, page, show

_AT = datetime(2026, 1, 1, tzinfo=UTC)
_TTL = timedelta(hours=1)
_XML = Path("examples/team-signoff/bundle/process.bpmn").read_bytes()


def _bundle(xml: bytes = _XML, content: bytes = b"Done") -> bytes:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", xml)
        archive.writestr("templates/message.txt", content)
    return data.getvalue()


@pytest.fixture
def designer(session: Session) -> GroupMembership:
    """Grant deployment rights and provide the example’s actors."""
    group = Group(name="Designers")
    user = User(display_name="Jane")
    session.add_all([group, Group(name="Finance"), user])
    session.flush()
    grant = GroupMembership(user_id=user.id, group_id=group.id, source=Source.local)
    session.add(grant)
    for name in ("jane", "joe", "alice", "emily"):
        session.add(Identity(provider="local", subject=name, user_id=user.id))
    session.flush()
    return grant


def _stored(deployed: DefinitionView) -> DefinitionView:
    """Drop the webhook warnings, which only the answer to a deployment has."""
    return deployed.model_copy(update={"unbound_webhooks": None})


@pytest.mark.story("US-DES-01")
def test_versions(session: Session, designer: GroupMembership) -> None:
    actor, key = designer.user_id, uuid4()
    raw = _bundle()
    first = deploy(session, actor, raw, key, _AT, _TTL)
    assert (first.name, first.version) == ("Team sign-off", 1)
    assert (first.start_kind, first.start_ref) == ("person", "jane")
    assert first.participants["finance"] == "group"
    assert (
        session.exec(
            select(DefinitionParticipant).where(DefinitionParticipant.name == "jane")
        )
        .one()
        .ref
        == actor
    )
    files = {
        f.path: f.content
        for f in session.exec(select(DefinitionAsset))
        if f.sha256 == sha256(f.content).hexdigest()
    }
    assert files == {"process.bpmn": _XML, "templates/message.txt": b"Done"}
    assert deploy(session, actor, raw, uuid4(), _AT, _TTL) == first
    changed = _bundle(content=b"Finished")
    with pytest.raises(RequestConflict):
        deploy(session, actor, changed, key, _AT, _TTL)
    second = deploy(session, actor, changed, uuid4(), _AT + _TTL / 2, _TTL)
    assert second.version == 2
    assert deploy(session, actor, raw, key, _AT + _TTL / 2, _TTL) == first
    assert deploy(session, actor, changed, key, _AT + _TTL, _TTL) == second
    session.expire_all()
    assert show(session, first.id) == _stored(first)
    events = session.exec(
        select(SystemEvent).where(
            SystemEvent.type == SystemEventType.DefinitionDeployed
        )
    ).all()
    assert len(events) == 2
    assert all(event.actor == str(actor) for event in events)
    result = page(session, 1, None)
    assert result.items == [_stored(second)]
    assert result.next_cursor == second.id
    last = page(session, 1, result.next_cursor)
    assert last.items == [_stored(first)]
    assert last.next_cursor is None


@pytest.mark.story("US-DES-01")
def test_restore_older_content(session: Session, designer: GroupMembership) -> None:
    actor, key = designer.user_id, uuid4()
    old, new = _bundle(), _bundle(content=b"Finished")
    first = deploy(session, actor, old, uuid4(), _AT, _TTL)
    deploy(session, actor, new, uuid4(), _AT, _TTL)
    restored = deploy(session, actor, old, key, _AT, _TTL)
    assert (restored.version, restored.bundle_hash) == (3, first.bundle_hash)
    assert restored.id != first.id
    assert deploy(session, actor, old, uuid4(), _AT, _TTL) == restored
    fourth = deploy(session, actor, new, uuid4(), _AT, _TTL)
    assert fourth.version == 4
    # A retry reports its own result and does not restore the content again.
    assert deploy(session, actor, old, key, _AT, _TTL) == restored
    assert page(session, 1, None, startable_by=actor).items == [_stored(fourth)]


@pytest.mark.story("US-DIS-07")
@pytest.mark.parametrize("group", ["Designers", "Administrators"])
def test_t19_editors(session: Session, designer: GroupMembership, group: str) -> None:
    """Active designers and administrators deploy and read files; nobody else does."""
    definition = deploy(session, designer.user_id, _bundle(), uuid4(), _AT, _TTL).id
    user = User(display_name="Pat")
    session.add(user)
    session.flush()
    with pytest.raises(PermissionError):
        deploy(session, user.id, _bundle(), uuid4(), _AT, _TTL)
    with pytest.raises(PermissionError):
        bundle_files(session, user.id, definition)
    role = session.exec(select(Group).where(Group.name == group)).one()
    session.add(GroupMembership(user_id=user.id, group_id=role.id, source=Source.local))
    session.flush()
    assert deploy(session, user.id, _bundle(), uuid4(), _AT, _TTL).id == definition
    assert len(bundle_files(session, user.id, definition)) == 2
    user.is_active = False
    session.flush()
    with pytest.raises(PermissionError):
        deploy(session, user.id, _bundle(), uuid4(), _AT, _TTL)
    with pytest.raises(PermissionError):
        bundle_files(session, user.id, definition)


def test_access(session: Session, designer: GroupMembership) -> None:
    actor, key = designer.user_id, uuid4()
    raw = _bundle(_XML.replace(b' name="Team sign-off"', b""))
    assert deploy(session, actor, raw, key, _AT, _TTL).name == "team_signoff"
    session.delete(designer)
    session.flush()
    with pytest.raises(PermissionError):
        deploy(session, actor, raw, key, _AT, _TTL)
    with pytest.raises(PermissionError):
        deploy(session, actor, b"invalid", uuid4(), _AT, _TTL)


def test_invalid(session: Session, designer: GroupMembership) -> None:
    for raw in (
        b"invalid",
        _bundle(_XML.replace(b'group="Finance"', b'group="Missing"')),
    ):
        with pytest.raises(ValueError):
            deploy(session, designer.user_id, raw, uuid4(), _AT, _TTL)
    assert page(session, 1, None).items == []
    with pytest.raises(ValueError):
        page(session, 1, uuid4())
    with pytest.raises(ValueError):
        page(session, 0, None)
    with pytest.raises(LookupError):
        show(session, uuid4())
