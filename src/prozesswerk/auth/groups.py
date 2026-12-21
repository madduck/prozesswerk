"""PostgreSQL group reconciliation and database-backed grants."""

import logging
from collections.abc import Mapping
from uuid import UUID

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, col, select

from ..config.oidc import OIDCConfig
from ..db.identity import Group, GroupMembership, Source, User
from .fields import StoredText

logger = logging.getLogger(__name__)
_GROUP_NAMES = TypeAdapter(list[StoredText])


def effective_groups(session: Session, user_id: UUID) -> set[str]:
    """Return the union of current local and provider grants."""
    return set(
        session.exec(
            select(Group.name)
            .join(GroupMembership)
            .where(GroupMembership.user_id == user_id)
        )
    )


def sync_groups(
    session: Session,
    user_id: UUID,
    claims: Mapping[str, object],
    config: OIDCConfig,
    *,
    refresh: bool,
) -> None:
    """Replace provider grants from verified claims inside the caller’s transaction.

    Raises:
        ValueError: The configured claim is not a list of group names.
    """
    try:
        raw = claims[config.groups_claim]
    except KeyError:
        if refresh:
            logger.warning(
                "oidc_groups_claim_missing: groups_claim %r is not in the ID token, "
                "so all oidc groups were removed. Claims present: %s.",
                config.groups_claim,
                ", ".join(sorted(claims)) or "none",
            )
        raw = []
    try:
        names = sorted(set(_GROUP_NAMES.validate_python(raw, strict=True)))
    except ValidationError:
        raise ValueError("invalid_oidc_groups_claim") from None
    # Serialise replacement across simultaneous logins, even for an empty set.
    session.exec(select(User.id).where(User.id == user_id).with_for_update()).one()
    if config.autocreate_groups and names:
        # Other users can introduce the same group in a concurrent transaction.
        session.execute(
            insert(Group)
            .values([{"name": name} for name in names])
            .on_conflict_do_nothing(index_elements=["name"])
        )
    session.execute(
        delete(GroupMembership).where(
            col(GroupMembership.user_id) == user_id,
            col(GroupMembership.source) == Source.oidc,
        )
    )
    group_ids = session.exec(select(Group.id).where(col(Group.name).in_(names)))
    session.add_all(
        GroupMembership(user_id=user_id, group_id=group_id, source=Source.oidc)
        for group_id in group_ids
    )
    session.flush()
