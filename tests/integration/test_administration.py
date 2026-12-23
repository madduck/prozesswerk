"""Exercise administration with the restricted runtime role."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from argon2 import PasswordHasher, Type, extract_parameters
from sqlalchemy import Engine, text
from sqlmodel import Session, select

from prozesswerk.auth.administration import (
    add_local_membership,
    create_group,
    create_local_user,
    list_groups,
    list_users,
    remove_local_membership,
)
from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.db.audit import SystemEvent, SystemEventType
from prozesswerk.db.identity import (
    GroupMembership,
    Identity,
    LocalCredential,
    Source,
    User,
)

WHEN = datetime(2026, 12, 17, tzinfo=UTC)
ADMINS = "Administrators"
PASSWORD = "disposable-test-passphrase"


@pytest.fixture
def admin(app_database: Engine) -> UUID:
    with Session(app_database) as db, db.begin():
        return bootstrap(db, "sam", PASSWORD, at=WHEN)


def test_create_list_and_audit(app_database: Engine, admin: UUID) -> None:
    with Session(app_database) as db, db.begin():
        group = create_group(db, admin, "Accounts", at=WHEN)
        user = create_local_user(db, admin, "alex", PASSWORD, at=WHEN)
        assert (
            db.exec(select(Identity).where(Identity.subject == "alex")).one().provider
            == "local"
        )
        credential = db.exec(
            select(LocalCredential).where(LocalCredential.user_id == user.id)
        ).one()
        assert extract_parameters(credential.password_hash).type == Type.ID
        assert PasswordHasher().verify(credential.password_hash, PASSWORD)
        with pytest.raises(ValueError, match="username_taken"):
            create_local_user(db, admin, "alex", PASSWORD, at=WHEN)
        with pytest.raises(ValueError, match="group_taken"):
            create_group(db, admin, "Accounts", at=WHEN)
        assert [u.display_name for u in list_users(db, admin, 50, None)] == [
            "alex",
            "sam",
        ]
        assert [g.name for g in list_groups(db, admin, 50, None)] == [
            "Accounts",
            ADMINS,
        ]
        assert add_local_membership(db, admin, user.id, group.name, at=WHEN)
        assert not add_local_membership(db, admin, user.id, group.name, at=WHEN)
        assert remove_local_membership(db, admin, user.id, group.name, at=WHEN)
        assert not remove_local_membership(db, admin, user.id, group.name, at=WHEN)
        events = db.exec(
            select(SystemEvent).where(SystemEvent.actor == str(admin))
        ).all()
        assert len(events) == 4
        assert all(event.occurred_at == WHEN for event in events)
        membership = {"user_id": str(user.id), "group_id": str(group.id)}
        assert {event.type: event.payload for event in events} == {
            SystemEventType.GroupCreated: {"group_id": str(group.id)},
            SystemEventType.LocalUserCreated: {"user_id": str(user.id)},
            SystemEventType.MembershipAdded: membership,
            SystemEventType.MembershipRemoved: membership,
        }


def test_permissions_and_missing_targets(app_database: Engine, admin: UUID) -> None:
    with Session(app_database) as db, db.begin():
        other = User(display_name="other")
        db.add(other)
        db.flush()
        for action in (
            lambda: list_users(db, other.id, 50, None),
            lambda: list_groups(db, other.id, 50, None),
            lambda: create_group(db, other.id, "team", at=WHEN),
            lambda: create_local_user(db, other.id, "new", PASSWORD, at=WHEN),
            lambda: add_local_membership(db, other.id, other.id, ADMINS, at=WHEN),
            lambda: remove_local_membership(db, other.id, admin, ADMINS, at=WHEN),
        ):
            with pytest.raises(PermissionError, match="administrator_required"):
                action()
        with pytest.raises(LookupError, match="user_not_found"):
            add_local_membership(db, admin, uuid4(), ADMINS, at=WHEN)
        with pytest.raises(LookupError, match="group_not_found"):
            remove_local_membership(db, admin, other.id, "missing", at=WHEN)
        other.is_active = False
        db.add(other)
        add_local_membership(db, admin, other.id, ADMINS, at=WHEN)
        with pytest.raises(PermissionError):
            list_users(db, other.id, 50, None)
        with pytest.raises(ValueError, match="last_active_administrator"):
            remove_local_membership(db, admin, admin, ADMINS, at=WHEN)
        assert len(list_users(db, admin, 50, None)) == 2


def test_oidc_grant_survives_and_rollback_is_atomic(
    app_database: Engine, admin: UUID
) -> None:
    with Session(app_database) as db:
        group = list_groups(db, admin, 50, None)[0]
        db.add(GroupMembership(user_id=admin, group_id=group.id, source=Source.oidc))
        db.flush()
        assert remove_local_membership(db, admin, admin, ADMINS, at=WHEN)
        assert db.exec(select(GroupMembership.source)).one() == Source.oidc
        create_group(db, admin, "temporary", at=WHEN)
        db.rollback()
        assert db.exec(select(GroupMembership.source)).one() == Source.local
        assert [g.name for g in list_groups(db, admin, 50, None)] == [ADMINS]
        assert (
            db.exec(select(SystemEvent.type)).one() == SystemEventType.AdminBootstrapped
        )


def test_disabled_login_cannot_keep_administration_access(
    app_database: Engine, admin: UUID
) -> None:
    with Session(app_database) as db, db.begin():
        other = User(display_name="other")
        db.add(other)
        db.flush()
        issuer = "oidc:https://example.org"
        db.add(Identity(user_id=other.id, provider=issuer, subject="person"))
        add_local_membership(db, admin, other.id, ADMINS, at=WHEN)
        with pytest.raises(ValueError, match="last_active_administrator"):
            remove_local_membership(
                db,
                other.id,
                other.id,
                ADMINS,
                at=WHEN,
                enabled_providers=frozenset({issuer}),
            )
        assert remove_local_membership(
            db, other.id, admin, ADMINS, at=WHEN, enabled_providers=frozenset({issuer})
        )


def test_concurrent_self_removals_leave_one_admin(
    app_database: Engine, admin: UUID
) -> None:
    with Session(app_database) as db, db.begin():
        other = create_local_user(db, admin, "alex", PASSWORD, at=WHEN).id
        add_local_membership(db, admin, other, ADMINS, at=WHEN)
    barrier = Barrier(2, timeout=10)

    def remove(actor: UUID) -> bool:
        with Session(app_database) as db, db.begin():
            db.execute(text("SET LOCAL lock_timeout = '5s'"))
            barrier.wait()
            try:
                return remove_local_membership(db, actor, actor, ADMINS, at=WHEN)
            except ValueError as exc:
                assert str(exc) == "last_active_administrator"
                return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(remove, [admin, other])) == [False, True]
    with Session(app_database) as db:
        assert db.exec(select(GroupMembership.user_id)).one() in (admin, other)
        assert (
            list(db.exec(select(SystemEvent.type))).count(
                SystemEventType.MembershipRemoved
            )
            == 1
        )
