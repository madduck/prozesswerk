"""Administer accounts and local grants in the caller’s transaction."""

from datetime import datetime
from uuid import UUID

from argon2 import PasswordHasher, Type
from sqlalchemy import or_, text
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, col, select

from ..db.audit import SystemEvent, SystemEventType
from ..db.identity import (
    Group,
    GroupMembership,
    Identity,
    LocalCredential,
    Source,
    User,
)
from ..db.runs import Task
from .groups import effective_groups
from .sessions import end_open_sessions


def require_admin(db: Session, actor_id: UUID) -> None:
    """Require a current grant on an active account."""
    grant = (
        select(User.id)
        .join(GroupMembership)
        .join(Group)
        .where(User.id == actor_id, User.is_active, Group.name == "Administrators")
    )
    if db.exec(grant).first() is None:
        raise PermissionError("administrator_required")


def _audit(
    db: Session, actor_id: UUID, at: datetime, event: SystemEventType, **ids: UUID
) -> None:
    db.add(
        SystemEvent(
            type=event,
            actor=str(actor_id),
            occurred_at=at,
            payload={key: str(value) for key, value in ids.items()},
        )
    )
    db.flush()


def list_users(db: Session, actor_id: UUID) -> list[User]:
    """List account profiles in display order, including inactive accounts."""
    require_admin(db, actor_id)
    return list(db.exec(select(User).order_by(col(User.display_name), col(User.id))))


def list_groups(db: Session, actor_id: UUID) -> list[Group]:
    """List all groups by name."""
    require_admin(db, actor_id)
    return list(db.exec(select(Group).order_by(col(Group.name))))


def create_group(db: Session, actor_id: UUID, name: str, *, at: datetime) -> Group:
    """Create an empty group or reject a duplicate name."""
    require_admin(db, actor_id)
    group: Group | None = db.execute(
        insert(Group)
        .values(name=name)
        .on_conflict_do_nothing(index_elements=["name"])
        .returning(Group)
    ).scalar_one_or_none()
    if group is None:
        raise ValueError("group_taken")
    _audit(db, actor_id, at, SystemEventType.GroupCreated, group_id=group.id)
    return group


def create_local_user(
    db: Session, actor_id: UUID, username: str, password: str, *, at: datetime
) -> User:
    """Create a local account without granting any memberships."""
    require_admin(db, actor_id)
    digest = PasswordHasher(type=Type.ID).hash(password)
    # Roll back the profile too if another request claimed the username.
    with db.begin_nested():
        user = User(display_name=username)
        db.add(user)
        db.flush()
        identity = db.execute(
            insert(Identity)
            .values(provider="local", subject=username, user_id=user.id)
            .on_conflict_do_nothing()
            .returning(col(Identity.user_id))
        ).scalar_one_or_none()
        if identity is None:
            raise ValueError("username_taken")
        db.add(LocalCredential(user_id=user.id, password_hash=digest))
        _audit(db, actor_id, at, SystemEventType.LocalUserCreated, user_id=user.id)
    return user


def _change_membership(
    db: Session,
    actor_id: UUID,
    user_id: UUID,
    group: str,
    *,
    at: datetime,
    add: bool,
    enabled_providers: frozenset[str] = frozenset(),
) -> bool:
    # Match bootstrap: wait for membership writers before checking grants.
    db.execute(text("LOCK TABLE group_membership IN SHARE ROW EXCLUSIVE MODE"))
    require_admin(db, actor_id)
    if db.get(User, user_id) is None:
        raise LookupError("user_not_found")
    group_id = db.exec(select(Group.id).where(Group.name == group)).one_or_none()
    if group_id is None:
        raise LookupError("group_not_found")
    grant = db.get(
        GroupMembership, (user_id, group_id, Source.local), populate_existing=True
    )
    if add == (grant is not None):
        return False
    if grant is None:
        db.add(GroupMembership(user_id=user_id, group_id=group_id, source=Source.local))
        event = SystemEventType.MembershipAdded
    else:
        if group == "Administrators":
            remaining = (
                select(User.id)
                .join(GroupMembership, col(GroupMembership.user_id) == User.id)
                .join(Identity, col(Identity.user_id) == User.id)
                .where(
                    User.is_active,
                    col(Identity.provider).in_(enabled_providers),
                    GroupMembership.group_id == group_id,
                    or_(
                        col(GroupMembership.user_id) != user_id,
                        col(GroupMembership.source) == Source.oidc,
                    ),
                )
            )
            if db.exec(remaining).first() is None:
                raise ValueError("last_active_administrator")
        db.delete(grant)
        event = SystemEventType.MembershipRemoved
    _audit(db, actor_id, at, event, user_id=user_id, group_id=group_id)
    return True


def add_local_membership(
    db: Session, actor_id: UUID, user_id: UUID, group: str, *, at: datetime
) -> bool:
    """Return whether the administrator added a local grant."""
    return _change_membership(db, actor_id, user_id, group, at=at, add=True)


def remove_local_membership(
    db: Session,
    actor_id: UUID,
    user_id: UUID,
    group: str,
    *,
    at: datetime,
    enabled_providers: frozenset[str] = frozenset({"local"}),
) -> bool:
    """Keep an active administrator with an enabled login method."""
    return _change_membership(
        db,
        actor_id,
        user_id,
        group,
        at=at,
        add=False,
        enabled_providers=enabled_providers,
    )


def deactivate_user(
    db: Session,
    actor_id: UUID,
    user_id: UUID,
    reason: str,
    *,
    at: datetime,
    enabled_providers: frozenset[str] = frozenset({"local"}),
) -> bool:
    """End an account’s sessions and record why, returning whether it changed.

    Raises:
        PermissionError: The actor is not an administrator.
        ValueError: The reason is blank, the account holds waiting tasks, or it
            is the last active administrator with an enabled login method.
        LookupError: The account does not exist.
    """
    db.execute(text("LOCK TABLE group_membership IN SHARE ROW EXCLUSIVE MODE"))
    require_admin(db, actor_id)
    if not reason.strip():
        raise ValueError("reason_required")
    user = db.get(User, user_id, with_for_update=True)
    if user is None:
        raise LookupError("user_not_found")
    if not user.is_active:
        return False
    waiting = db.exec(
        select(Task.id).where(Task.actor_id == user_id, col(Task.status) == "waiting")
    ).first()
    if waiting is not None:
        raise ValueError("user_has_waiting_tasks")
    remaining = (
        select(User.id)
        .join(GroupMembership, col(GroupMembership.user_id) == User.id)
        .join(Group, col(Group.id) == GroupMembership.group_id)
        .join(Identity, col(Identity.user_id) == User.id)
        .where(
            User.id != user_id,
            User.is_active,
            col(Identity.provider).in_(enabled_providers),
            Group.name == "Administrators",
        )
    )
    admin = "Administrators" in effective_groups(db, user_id)
    if admin and db.exec(remaining).first() is None:
        raise ValueError("last_active_administrator")
    user.is_active = False
    db.add(user)
    end_open_sessions(db, actor_id, user_id, reason, at=at)
    db.add(
        SystemEvent(
            type=SystemEventType.UserDeactivated,
            actor=str(actor_id),
            occurred_at=at,
            payload={"user_id": str(user_id), "reason": reason},
        )
    )
    db.flush()
    return True
