"""Reconcile validated provider claims with PostgreSQL memberships."""

import logging

import pytest
from sqlmodel import Session, select

from prozesswerk.auth.groups import effective_groups, sync_groups
from prozesswerk.config.oidc import OIDCConfig
from prozesswerk.db.identity import Group, GroupMembership, Source, User


@pytest.mark.story("US-AUTH-03")
def test_refresh_removes_only_provider_grants(session: Session) -> None:
    user = User(display_name="Jane")
    other = User(display_name="Alex")
    team = Group(name="Team")
    session.add_all([user, other, team])
    session.flush()
    session.add(GroupMembership(user_id=user.id, group_id=team.id, source=Source.local))
    config = OIDCConfig()
    claims = {"groups": ["Team", "Team", "Administrators", "unknown"]}
    for person in (user, other):
        sync_groups(session, person.id, claims, config, refresh=False)
    assert effective_groups(session, user.id) == {"Team", "Administrators"}
    assert session.exec(select(Group).where(Group.name == "unknown")).first() is None
    sync_groups(session, user.id, {"groups": []}, config, refresh=True)
    assert effective_groups(session, user.id) == {"Team"}
    assert session.exec(
        select(GroupMembership.source).where(GroupMembership.user_id == user.id)
    ).all() == [Source.local]
    assert effective_groups(session, other.id) == {"Team", "Administrators"}


def test_missing_claim_clears_grants_and_warns_only_at_refresh(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    user = User(display_name="Jane")
    session.add(user)
    session.flush()
    config = OIDCConfig(groups_claim="teams", autocreate_groups=True)
    with caplog.at_level(logging.WARNING):
        sync_groups(session, user.id, {}, config, refresh=False)
        assert not caplog.records
        sync_groups(
            session,
            user.id,
            {"teams": ["Finance", "Administrators"]},
            config,
            refresh=False,
        )
        assert effective_groups(session, user.id) == {"Finance", "Administrators"}
        sync_groups(
            session, user.id, {"groups": ["Administrators"]}, config, refresh=True
        )
    assert effective_groups(session, user.id) == set()
    assert [record.message for record in caplog.records] == [
        (
            "oidc_groups_claim_missing: groups_claim 'teams' is not in the ID token, "
            "so all oidc groups were removed. Claims present: groups."
        )
    ]


@pytest.mark.parametrize(
    "bad",
    [
        "Administrators",
        ["Team", 1],
        ["Finance\x00Other"],
        ["\ud800"],
        None,
        {"Administrators": True},
    ],
)
def test_malformed_claim_fails_before_writing(session: Session, bad: object) -> None:
    user = User(display_name="Jane")
    session.add(user)
    session.flush()
    with pytest.raises(ValueError, match="invalid_oidc_groups_claim"):
        sync_groups(session, user.id, {"groups": bad}, OIDCConfig(), refresh=False)
    assert effective_groups(session, user.id) == set()
    sync_groups(
        session, user.id, {"groups": ["Administrators"]}, OIDCConfig(), refresh=False
    )
    with pytest.raises(ValueError, match="invalid_oidc_groups_claim"):
        sync_groups(session, user.id, {"groups": bad}, OIDCConfig(), refresh=True)
    assert effective_groups(session, user.id) == {"Administrators"}


def test_rollback_restores_memberships_and_drops_new_groups(session: Session) -> None:
    user = User(display_name="Jane")
    session.add(user)
    session.flush()
    config = OIDCConfig(autocreate_groups=True)
    sync_groups(session, user.id, {"groups": ["Administrators"]}, config, refresh=False)
    with session.begin_nested() as transaction:
        sync_groups(session, user.id, {"groups": ["New"]}, config, refresh=True)
        assert effective_groups(session, user.id) == {"New"}
        transaction.rollback()
    assert effective_groups(session, user.id) == {"Administrators"}
    assert session.exec(select(Group).where(Group.name == "New")).first() is None
