"""Identity and group constraints on the migrated PostgreSQL database."""

from uuid import UUID

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from prozesswerk.db.identity import (
    Group,
    GroupMembership,
    Identity,
    LocalCredential,
    Source,
    User,
)


def test_provider_and_subject_not_email_identify_users(session: Session) -> None:
    email = "alex@example.org"
    local = User(display_name="Alex", email=email)
    remote = User(display_name="Alex", email=email)
    session.add_all([local, remote])
    session.flush()
    session.add_all(
        [
            Identity(user_id=local.id, provider="local", subject="alex"),
            Identity(
                user_id=remote.id, provider="oidc:https://example.org", subject="alex"
            ),
            LocalCredential(user_id=local.id, password_hash="test-digest"),
        ]
    )
    session.flush()
    assert len(session.exec(select(User).where(User.email == email)).all()) == 2
    assert session.get(LocalCredential, remote.id) is None
    credential = session.get(LocalCredential, local.id)
    assert credential is not None
    assert credential.model_dump() == {"user_id": local.id}
    assert "test-digest" not in repr(credential)
    with pytest.raises(IntegrityError) as error, session.begin_nested():
        session.add(Identity(user_id=remote.id, provider="local", subject="alex"))
        session.flush()
    assert error.value.orig.sqlstate == "23505"


def test_independent_membership_sources(session: Session) -> None:
    admin = session.exec(select(Group).where(Group.name == "Administrators")).one()
    user = User(display_name="Alex")
    session.add(user)
    session.flush()
    for source in (Source.local, Source.oidc):
        session.add(GroupMembership(user_id=user.id, group_id=admin.id, source=source))
    session.flush()
    assert set(session.exec(select(GroupMembership.source))) == {
        Source.local,
        Source.oidc,
    }
    with pytest.raises(IntegrityError) as error, session.begin_nested():
        session.connection().exec_driver_sql(
            "UPDATE group_membership SET source = 'other'"
        )
    assert error.value.orig.sqlstate == "23514"
    with pytest.raises(IntegrityError) as error, session.begin_nested():
        session.add(
            GroupMembership(user_id=UUID(int=0), group_id=admin.id, source=Source.local)
        )
        session.flush()
    assert error.value.orig.sqlstate == "23503"
    with pytest.raises(IntegrityError) as error, session.begin_nested():
        session.add(Group(name="Administrators"))
        session.flush()
    assert error.value.orig.sqlstate == "23505"
