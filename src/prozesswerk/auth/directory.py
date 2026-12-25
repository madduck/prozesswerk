"""The logins and groups that a process can name (ADR-0112)."""

from uuid import UUID

from sqlmodel import Session, col, select

from ..db.identity import Group, Identity, User
from .administration import require_definition_editor


def list_directory(
    db: Session, actor_id: UUID, include_inactive: bool
) -> tuple[list[tuple[Identity, User]], list[Group]]:
    """List every login and group, leaving out deactivated accounts by default.

    Raises:
        PermissionError: The actor is not an active designer or administrator.
    """
    require_definition_editor(db, actor_id)
    logins = (
        select(Identity, User)
        .join(User, col(Identity.user_id) == col(User.id))
        .order_by(col(User.display_name), col(Identity.provider), col(Identity.subject))
    )
    if not include_inactive:
        logins = logins.where(col(User.is_active))
    groups = select(Group).order_by(col(Group.name))
    return [(identity, user) for identity, user in db.exec(logins)], list(
        db.exec(groups)
    )
