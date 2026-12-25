"""The logins and groups that a process can name (ADR-0114)."""

from collections import defaultdict
from uuid import UUID

from sqlmodel import Session, col, select

from ..db.identity import Group, GroupMembership, Identity, User
from .administration import require_definition_editor

Login = tuple[Identity, User]


def list_directory(
    db: Session, actor_id: UUID, include_inactive: bool
) -> tuple[list[Login], list[tuple[Group, list[Login]]]]:
    """List every login and each group with its members' logins.

    Deactivated accounts are left out, unless `include_inactive` is true.

    Raises:
        PermissionError: The actor is not an active designer or administrator.
    """
    require_definition_editor(db, actor_id)
    logins = (
        select(Identity, User)
        .join(User, col(Identity.user_id) == col(User.id))
        .order_by(col(User.display_name), col(Identity.provider), col(Identity.subject))
    )
    members = (
        select(GroupMembership.group_id, Identity, User)
        .join(User, col(GroupMembership.user_id) == col(User.id))
        .join(Identity, col(Identity.user_id) == col(User.id))
        .order_by(col(User.display_name), col(Identity.provider), col(Identity.subject))
    )
    if not include_inactive:
        logins = logins.where(col(User.is_active))
        members = members.where(col(User.is_active))
    by_group: dict[UUID, list[Login]] = defaultdict(list)
    for group_id, identity, user in db.exec(members):
        by_group[group_id].append((identity, user))
    groups = select(Group).order_by(col(Group.name))
    return (
        [(identity, user) for identity, user in db.exec(logins)],
        [(group, by_group[group.id]) for group in db.exec(groups)],
    )
