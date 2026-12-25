"""Designers see the logins and groups a process can name, and nothing about sign-in."""

import pytest
from sqlmodel import Session, select

from prozesswerk.db.identity import Group, GroupMembership, Identity, Source

from .test_kickoff import _Api, api  # noqa: F401


@pytest.fixture
def directory_api(api: _Api) -> _Api:  # noqa: F811
    """Give Ben an OIDC login, and deactivate Joe."""
    with Session(api.engine) as db, db.begin():
        db.add(
            Identity(
                user_id=api.users["ben"].id,
                provider="oidc:https://example.org",
                subject="ben-sub",
            )
        )
        api.users["joe"].is_active = False
        db.add(api.users["joe"])
    return api


@pytest.mark.story("US-DES-09")
def test_a_designer_sees_active_logins_and_every_group(directory_api: _Api) -> None:
    """The list has provider, subject and display name, and excludes deactivated accounts."""
    body = directory_api("jane", "GET", "directory")

    assert sorted(body["people"], key=lambda p: p["subject"]) == [
        {
            "provider": "local",
            "subject": "alice",
            "display_name": "alice",
            "is_active": True,
        },
        {
            "provider": "local",
            "subject": "ben",
            "display_name": "ben",
            "is_active": True,
        },
        {
            "provider": "oidc:https://example.org",
            "subject": "ben-sub",
            "display_name": "ben",
            "is_active": True,
        },
        {
            "provider": "local",
            "subject": "emily",
            "display_name": "emily",
            "is_active": True,
        },
        {
            "provider": "local",
            "subject": "jane",
            "display_name": "jane",
            "is_active": True,
        },
    ]
    assert [g["name"] for g in body["groups"]] == [
        "Administrators",
        "Designers",
        "Empty",
        "Finance",
        "Starters",
    ]


@pytest.mark.story("US-DES-09")
def test_the_directory_carries_no_sign_in_data(directory_api: _Api) -> None:
    """Only the reference, display name and status of each login are sent."""
    body = directory_api("jane", "GET", "directory")

    assert all(
        set(person) == {"provider", "subject", "display_name", "is_active"}
        for person in body["people"]
    )
    assert all(set(group) == {"name"} for group in body["groups"])


@pytest.mark.story("US-DES-09")
def test_deactivated_accounts_appear_only_when_asked(directory_api: _Api) -> None:
    """The flag defaults to false and adds deactivated accounts when true."""
    everyone = directory_api("jane", "GET", "directory?include_inactive=true")

    joe = [p for p in everyone["people"] if p["subject"] == "joe"]
    assert joe == [
        {
            "provider": "local",
            "subject": "joe",
            "display_name": "joe",
            "is_active": False,
        }
    ]
    default = directory_api("jane", "GET", "directory")
    assert "joe" not in [p["subject"] for p in default["people"]]


@pytest.mark.story("US-DES-09")
def test_only_designers_and_administrators_read_the_directory(
    directory_api: _Api,
) -> None:
    """A plain member is refused, and an administrator is allowed."""
    directory_api("ben", "GET", "directory", status=403)

    with Session(directory_api.engine) as db, db.begin():
        admins = db.exec(select(Group).where(Group.name == "Administrators")).one()
        db.add(
            GroupMembership(
                user_id=directory_api.users["alice"].id,
                group_id=admins.id,
                source=Source.local,
            )
        )
    body = directory_api("alice", "GET", "directory")
    assert len(body["groups"]) == 5
