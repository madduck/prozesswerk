"""Create the initial local administrator on the server."""

from datetime import datetime
from uuid import UUID

from argon2 import PasswordHasher, Type
from sqlalchemy import text
from sqlmodel import Session, select

from ..db.audit import SystemEvent, SystemEventType
from ..db.identity import (
    Group,
    GroupMembership,
    Identity,
    LocalCredential,
    Source,
    User,
)


class AdministratorExists(Exception):
    """The installation already has an administrator."""


class UsernameTaken(Exception):
    """A local identity already uses this username."""


def bootstrap(session: Session, username: str, password: str, *, at: datetime) -> UUID:
    """Create one local administrator and audit event in the caller’s transaction.

    Raises:
        AdministratorExists: Either membership source already grants administration.
        UsernameTaken: The local username belongs to an existing identity.
    """
    digest = PasswordHasher(type=Type.ID).hash(password)
    # PostgreSQL: serialise the empty-set check with every membership writer.
    session.execute(text("LOCK TABLE group_membership IN SHARE ROW EXCLUSIVE MODE"))
    group_id = session.exec(
        select(Group.id).where(Group.name == "Administrators")
    ).one()
    if (
        session.exec(
            select(GroupMembership.user_id).where(GroupMembership.group_id == group_id)
        ).first()
        is not None
    ):
        raise AdministratorExists
    if session.get(Identity, ("local", username)) is not None:
        raise UsernameTaken
    actor = session.execute(text("SELECT session_user")).scalar_one()
    user = User(display_name=username)
    session.add(user)
    session.flush()
    session.add_all(
        [
            Identity(user_id=user.id, provider="local", subject=username),
            LocalCredential(user_id=user.id, password_hash=digest),
            GroupMembership(user_id=user.id, group_id=group_id, source=Source.local),
            SystemEvent(
                type=SystemEventType.AdminBootstrapped,
                actor=actor,
                occurred_at=at,
                payload={"user_id": str(user.id)},
            ),
        ]
    )
    session.flush()
    return user.id
