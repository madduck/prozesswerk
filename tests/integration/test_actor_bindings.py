"""Bind declared slots to directory IDs without snapshotting members."""

import pytest
from sqlmodel import Session

from prozesswerk.db.identity import Group, Identity, User
from prozesswerk.processes.actors import actor_slots, bind_slots
from prozesswerk.processes.bpmn import BPMN, PW, parse_bpmn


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
    <extensionElements><pw:actors>
      <pw:actor name="writer" person="jane"/>
      <pw:actor name="reviewer" person="jane" provider="{provider}"/>
      <pw:actor name="editors" group="Editors"/>
    </pw:actors></extensionElements></process></definitions>'''.encode()
    )
    assert bind_slots(session, actor_slots(doc)) == {
        "writer": local.id,
        "reviewer": remote.id,
        "editors": team.id,
    }


@pytest.mark.parametrize("attr", ['person="missing"', 'group="missing"'])
def test_unknown_binding(session: Session, attr: str) -> None:
    doc = parse_bpmn(
        f'''<definitions xmlns="{BPMN}" xmlns:pw="{PW}"><process>
    <extensionElements><pw:actors><pw:actor name="writer" {attr}/></pw:actors></extensionElements></process></definitions>'''.encode()
    )
    with pytest.raises(ValueError, match="unknown_actor_slot:writer"):
        bind_slots(session, actor_slots(doc))
