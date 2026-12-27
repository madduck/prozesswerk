"""Administer accounts and local grants in the caller’s transaction."""

from datetime import datetime, timedelta
from hashlib import sha256
from ipaddress import IPv4Address, IPv6Address
from uuid import UUID

from argon2 import PasswordHasher, Type
from argon2.exceptions import VerificationError
from sqlalchemy import delete, func, or_, text, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, col, select

from ..db.audit import SystemEvent, SystemEventType
from ..db.definitions import DefinitionParticipant
from ..db.identity import (
    Group,
    GroupMembership,
    Identity,
    LocalCredential,
    Source,
    User,
)
from ..db.runs import Activation, CommandReceipt, Run, Task, closes
from .groups import effective_groups
from .local import LocalLogin, Refusal
from .sessions import end_open_sessions

_PASSWORD_OPERATION = "set_password"
_REACTIVATION_OPERATION = "reactivate_user"
_DISPLAY_NAME_OPERATION = "set_display_name"


def _require_group(db: Session, actor_id: UUID, *names: str, error: str) -> None:
    grant = (
        select(User.id)
        .join(GroupMembership)
        .join(Group)
        .where(User.id == actor_id, User.is_active, col(Group.name).in_(names))
    )
    if db.exec(grant).first() is None:
        raise PermissionError(error)


def require_admin(db: Session, actor_id: UUID) -> None:
    """Require a current grant on an active account."""
    _require_group(db, actor_id, "Administrators", error="administrator_required")


def require_definition_editor(db: Session, actor_id: UUID) -> None:
    """Require an active designer or administrator (ADR-0035)."""
    _require_group(
        db, actor_id, "Administrators", "Designers", error="definition_editor_required"
    )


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


def list_users(
    db: Session, actor_id: UUID, limit: int, after: tuple[str, UUID] | None
) -> list[User]:
    """List up to `limit` account profiles after `after`, in display order.

    Inactive accounts are included. The position is a keyset (ADR-0100).
    """
    require_admin(db, actor_id)
    query = select(User)
    if after is not None:
        query = query.where(tuple_(col(User.display_name), col(User.id)) > after)
    return list(
        db.exec(query.order_by(col(User.display_name), col(User.id)).limit(limit))
    )


def local_login_ids(db: Session, actor_id: UUID, user_ids: list[UUID]) -> set[UUID]:
    """Return which of the given accounts have a local login, for the admin list."""
    require_admin(db, actor_id)
    return set(
        db.exec(
            select(Identity.user_id).where(
                Identity.provider == "local", col(Identity.user_id).in_(user_ids)
            )
        )
    )


def list_groups(
    db: Session, actor_id: UUID, limit: int, after: tuple[str, UUID] | None
) -> list[Group]:
    """List up to `limit` groups after `after`, by name (ADR-0100)."""
    require_admin(db, actor_id)
    query = select(Group)
    if after is not None:
        query = query.where(tuple_(col(Group.name), col(Group.id)) > after)
    return list(db.exec(query.order_by(col(Group.name), col(Group.id)).limit(limit)))


def list_memberships(
    db: Session, actor_id: UUID
) -> list[tuple[GroupMembership, Group, User]]:
    """List every membership with its group and user, for the admin pages."""
    require_admin(db, actor_id)
    # shortcut: loads every membership on each page request, upgrade to a filtered query when the page is slow
    return list(
        db.exec(
            select(GroupMembership, Group, User)
            .join(Group, col(GroupMembership.group_id) == col(Group.id))
            .join(User, col(GroupMembership.user_id) == col(User.id))
            .order_by(col(Group.name), col(User.display_name), col(User.id))
        ).all()
    )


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


def delete_group(db: Session, actor_id: UUID, name: str, *, at: datetime) -> None:
    """Remove a group and every membership in it, unless it is in use (ADR-0084).

    Raises:
        PermissionError: The actor is not an administrator.
        LookupError: The group does not exist.
        ValueError: The group is `Administrators`, or a deployed definition names it.
    """
    require_admin(db, actor_id)
    group = db.exec(select(Group).where(Group.name == name)).one_or_none()
    if group is None:
        raise LookupError("group_not_found")
    if name == "Administrators":
        raise ValueError("group_protected")
    named = db.exec(
        select(DefinitionParticipant.name).where(
            col(DefinitionParticipant.kind) == "group",
            col(DefinitionParticipant.ref) == group.id,
        )
    ).first()
    if named is not None:
        raise ValueError("group_in_use")
    _audit(db, actor_id, at, SystemEventType.GroupDeleted, group_id=group.id)
    db.exec(delete(GroupMembership).where(col(GroupMembership.group_id) == group.id))
    db.delete(group)
    db.flush()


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


def _closes_alone(db: Session, user_id: UUID) -> bool:
    """Tell whether an open vote waits for this person and no other active one."""
    votes = db.exec(
        select(Activation.closers)
        .join(Run, col(Run.id) == col(Activation.run_id))
        .where(
            closes(user_id),
            Activation.status == "open",
            col(Activation.reverted_seq).is_(None),
            Run.status == "running",
        )
    ).all()
    closers = {closer for vote in votes for closer in vote or ()} - {user_id}
    active = set(
        db.exec(
            select(User.id).where(
                col(User.id).in_(closers), col(User.is_active).is_(True)
            )
        )
    )
    return any(not active & set(vote or ()) for vote in votes)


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
        ValueError: The reason is blank, the account holds waiting tasks, nobody
            else could close an open vote (ADR-0129), or it is the last active administrator with an enabled login method.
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
    if _closes_alone(db, user_id):
        raise ValueError("user_closes_open_vote")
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


def change_password(
    db: Session,
    actor_id: UUID,
    user_id: UUID,
    password: str,
    *,
    current: str | None,
    session_id: UUID,
    login: LocalLogin,
    address: IPv4Address | IPv6Address,
    key: UUID,
    retention: timedelta,
    at: datetime,
) -> Refusal | None:
    """Set a local password and end the account’s other sessions.

    An account holder must give the current password, checked with the login
    limits. An administrator may set another account’s password without it.
    A retry with the same key succeeds when the new password matches the
    stored hash, without asking for the current password again.

    Returns:
        ``Refusal`` when the current password is wrong or limited. The caller
        must commit before it reports the refusal.

    Raises:
        PermissionError: The actor may not change this password.
        LookupError: The account has no local password.
        ValueError: The key was used for a different account or password.
    """
    identity = (actor_id, _PASSWORD_OPERATION, key)
    db.exec(select(func.pg_advisory_xact_lock(func.hashtext(f"command:{identity}"))))
    if actor_id != user_id:
        require_admin(db, actor_id)
    credential = db.get(LocalCredential, user_id, with_for_update=True)
    if credential is None:
        raise LookupError("local_account_not_found")
    fingerprint = sha256(user_id.bytes).digest()
    previous = db.get(CommandReceipt, identity)
    if previous is not None and previous.expires_at > at:
        if previous.fingerprint != fingerprint:
            raise ValueError
        try:
            PasswordHasher(type=Type.ID).verify(credential.password_hash, password)
        except VerificationError:
            raise ValueError from None
        return None
    if actor_id == user_id:
        if current is None:
            raise PermissionError("current_password_required")
        username = db.exec(
            select(Identity.subject).where(
                Identity.provider == "local", Identity.user_id == user_id
            )
        ).one()
        checked = login.verify(db, username, current, address, at=at)
        if isinstance(checked, Refusal):
            return checked
    credential.password_hash = PasswordHasher(type=Type.ID).hash(password)
    db.add(credential)
    end_open_sessions(
        db,
        actor_id,
        user_id,
        "password changed",
        at=at,
        keep=session_id if actor_id == user_id else None,
    )
    _audit(db, actor_id, at, SystemEventType.PasswordChanged, user_id=user_id)
    db.merge(
        CommandReceipt(
            actor_id=actor_id,
            operation=_PASSWORD_OPERATION,
            key=key,
            fingerprint=fingerprint,
            result={},
            expires_at=at + retention,
        )
    )
    db.flush()
    return None


def reactivate_user(
    db: Session,
    actor_id: UUID,
    user_id: UUID,
    *,
    key: UUID,
    retention: timedelta,
    at: datetime,
) -> None:
    """Allow an account to sign in again, leaving its ended sessions ended.

    An active account is left unchanged and records no event. A retry with the
    same key changes nothing, so the first response stands (ADR-0085).

    Raises:
        PermissionError: The actor is not an administrator.
        LookupError: The account does not exist.
        ValueError: The key was used for a different account.
    """
    identity = (actor_id, _REACTIVATION_OPERATION, key)
    db.exec(select(func.pg_advisory_xact_lock(func.hashtext(f"command:{identity}"))))
    require_admin(db, actor_id)
    fingerprint = sha256(user_id.bytes).digest()
    previous = db.get(CommandReceipt, identity)
    if previous is not None and previous.expires_at > at:
        if previous.fingerprint != fingerprint:
            raise ValueError
        return
    user = db.get(User, user_id, with_for_update=True)
    if user is None:
        raise LookupError("user_not_found")
    if not user.is_active:
        user.is_active = True
        db.add(user)
        _audit(db, actor_id, at, SystemEventType.UserReactivated, user_id=user_id)
    db.merge(
        CommandReceipt(
            actor_id=actor_id,
            operation=_REACTIVATION_OPERATION,
            key=key,
            fingerprint=fingerprint,
            result={},
            expires_at=at + retention,
        )
    )
    db.flush()


def change_display_name(
    db: Session,
    actor_id: UUID,
    user_id: UUID,
    name: str,
    *,
    key: UUID,
    retention: timedelta,
    at: datetime,
) -> None:
    """Rename a local account, recording the old and new names (ADR-0086).

    The account holder may rename their own account, and an administrator may
    rename any account. Identity-provider names come from claims, so only
    accounts with a local login can be renamed here. A retry with the same key
    changes nothing.

    Raises:
        PermissionError: The actor is neither the holder nor an administrator.
        LookupError: The account does not exist or has no local login.
        ValueError: The key was used for a different account or name.
    """
    identity = (actor_id, _DISPLAY_NAME_OPERATION, key)
    db.exec(select(func.pg_advisory_xact_lock(func.hashtext(f"command:{identity}"))))
    if actor_id != user_id:
        require_admin(db, actor_id)
    user = db.get(User, user_id, with_for_update=True)
    linked = db.exec(
        select(Identity.user_id).where(
            Identity.provider == "local", col(Identity.user_id) == user_id
        )
    ).first()
    if user is None or linked is None:
        raise LookupError("local_account_not_found")
    fingerprint = sha256(user_id.bytes + name.encode()).digest()
    previous = db.get(CommandReceipt, identity)
    if previous is not None and previous.expires_at > at:
        if previous.fingerprint != fingerprint:
            raise ValueError
        return
    if user.display_name != name:
        db.add(
            SystemEvent(
                type=SystemEventType.DisplayNameChanged,
                actor=str(actor_id),
                occurred_at=at,
                payload={
                    "user_id": str(user_id),
                    "old_display_name": user.display_name,
                    "new_display_name": name,
                },
            )
        )
        user.display_name = name
        db.add(user)
    db.merge(
        CommandReceipt(
            actor_id=actor_id,
            operation=_DISPLAY_NAME_OPERATION,
            key=key,
            fingerprint=fingerprint,
            result={},
            expires_at=at + retention,
        )
    )
    db.flush()
