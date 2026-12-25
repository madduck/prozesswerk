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
    assert all(set(group) == {"name", "members"} for group in body["groups"])
    assert all(
        set(member) == {"provider", "subject", "display_name", "is_active"}
        for group in body["groups"]
        for member in group["members"]
    )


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


@pytest.mark.story("US-DES-09")
def test_groups_list_their_members_and_deactivated_ones_only_when_asked(
    directory_api: _Api,
) -> None:
    """Finance lists Ben's two logins. Joe is listed in Empty only with the flag."""
    with Session(directory_api.engine) as db, db.begin():
        empty = db.exec(select(Group).where(Group.name == "Empty")).one()
        joe = db.exec(select(Identity.user_id).where(Identity.subject == "joe")).one()
        db.add(
            GroupMembership(
                user_id=joe,
                group_id=empty.id,
                source=Source.local,
            )
        )
    default = directory_api("jane", "GET", "directory")
    members = {g["name"]: g["members"] for g in default["groups"]}
    assert [(m["provider"], m["subject"]) for m in members["Finance"]] == [
        ("local", "ben"),
        ("oidc:https://example.org", "ben-sub"),
    ]
    assert members["Empty"] == []
    everyone = directory_api("jane", "GET", "directory?include_inactive=true")
    listed = {g["name"]: g["members"] for g in everyone["groups"]}
    assert [m["subject"] for m in listed["Empty"]] == ["joe"]
    assert listed["Empty"][0]["is_active"] is False
