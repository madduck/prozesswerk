"""Bind declared participants to directory IDs without snapshotting members."""

import pytest
from sqlmodel import Session

from prozesswerk.db.identity import Group, Identity, User
from prozesswerk.processes.bpmn import BPMN, PW, parse_bpmn
from prozesswerk.processes.participants import bind_participants, declared_participants


def test_scoped_subjects_and_empty_group(session: Session) -> None:
    local = User(display_name="Jane")
    remote = User(display_name="Jane")
    team = Group(name="Editors")
    session.add_all([local, remote, team])
    session.flush()
    provider = "oidc:https://example.org"
    session.add_all(
        [
            Identity(user_id=local.id, provider="local", subject="jane"),
            Identity(user_id=remote.id, provider=provider, subject="jane"),
        ]
    )
    session.flush()
    doc = parse_bpmn(
        f'''<definitions xmlns="{BPMN}" xmlns:pw="{PW}"><process>
    <extensionElements><pw:participants>
      <pw:participant name="writer" person="jane"/>
      <pw:participant name="reviewer" person="jane" provider="{provider}"/>
      <pw:participant name="editors" group="Editors"/>
    </pw:participants></extensionElements></process></definitions>'''.encode()
    )
    assert bind_participants(session, declared_participants(doc)) == {
        "writer": local.id,
        "reviewer": remote.id,
        "editors": team.id,
    }


@pytest.mark.parametrize("attr", ['person="missing"', 'group="missing"'])
def test_unknown_binding(session: Session, attr: str) -> None:
    doc = parse_bpmn(
        f'''<definitions xmlns="{BPMN}" xmlns:pw="{PW}"><process>
    <extensionElements><pw:participants><pw:participant name="writer" {attr}/></pw:participants></extensionElements></process></definitions>'''.encode()
    )
    with pytest.raises(ValueError, match="unknown_participant:writer"):
        bind_participants(session, declared_participants(doc))


@pytest.mark.story("US-DES-10")
def test_people_list_binds_each_user_once(session: Session) -> None:
    """Two identities of one user name that user once (ADR-0114)."""
    jane = User(display_name="Jane")
    ben = User(display_name="Ben")
    session.add_all([jane, ben])
    session.flush()
    provider = "oidc:https://example.org"
    session.add_all(
        [
            Identity(user_id=jane.id, provider="local", subject="jane"),
            Identity(user_id=jane.id, provider=provider, subject="jane-remote"),
            Identity(user_id=ben.id, provider=provider, subject="ben"),
        ]
    )
    session.flush()
    doc = parse_bpmn(
        f'''<definitions xmlns="{BPMN}" xmlns:pw="{PW}"><process>
    <extensionElements><pw:participants>
      <pw:participant name="party">
        <pw:member person="jane"/>
        <pw:member person="jane-remote" provider="{provider}"/>
        <pw:member person="ben" provider="{provider}"/>
      </pw:participant>
    </pw:participants></extensionElements></process></definitions>'''.encode()
    )
    bindings = bind_participants(session, declared_participants(doc))
    assert bindings == {"party": tuple(sorted([jane.id, ben.id]))}


@pytest.mark.story("US-DES-10")
def test_unknown_member_of_a_people_list(session: Session) -> None:
    session.add(User(display_name="Jane"))
    session.flush()
    doc = parse_bpmn(
        f'''<definitions xmlns="{BPMN}" xmlns:pw="{PW}"><process>
    <extensionElements><pw:participants>
      <pw:participant name="party"><pw:member person="missing"/></pw:participant>
    </pw:participants></extensionElements></process></definitions>'''.encode()
    )
    with pytest.raises(ValueError, match="unknown_participant:party"):
        bind_participants(session, declared_participants(doc))
