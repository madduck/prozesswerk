"""Choices an account holder makes for themselves (ADR-0118)."""

import json
from uuid import UUID

from sqlalchemy import func
from sqlmodel import Session, col, select

from ..db.identity import User, UserPreferences

MAX_BYTES = 16 * 1024
MAX_CLIENTS = 10


def change_locale(db: Session, user_id: UUID, locale: str | None) -> None:
    """Set or clear the holder’s language.

    Raises:
        LookupError: The account does not exist.
    """
    user = db.get(User, user_id)
    if user is None:
        raise LookupError("user_not_found")
    user.locale = locale
    db.add(user)


def read_preferences(db: Session, user_id: UUID, client: str) -> dict[str, object]:
    """Return what one interface stored for the holder, or an empty object."""
    row = db.get(UserPreferences, (user_id, client))
    return {} if row is None else row.data


def change_preferences(
    db: Session, user_id: UUID, client: str, changes: dict[str, object]
) -> dict[str, object]:
    """Merge top-level keys into one interface’s settings and return the result.

    A null value removes its key. Removing the last key removes the row.

    Raises:
        LookupError: The account does not exist.
        ValueError: The result is too large, or too many interfaces store settings.
    """
    # Lock the account, not the row: the row may not exist, and the count needs it.
    # NO KEY keeps other tables free to insert rows that reference the account.
    lock = select(User.id).where(User.id == user_id).with_for_update(key_share=True)
    if db.exec(lock).one_or_none() is None:
        raise LookupError("user_not_found")
    row = db.get(UserPreferences, (user_id, client))
    merged = {
        key: value
        for key, value in {**(row.data if row else {}), **changes}.items()
        if value is not None
    }
    if not merged:
        if row is not None:
            db.delete(row)
        return merged
    if len(json.dumps(merged, ensure_ascii=False).encode()) > MAX_BYTES:
        raise ValueError("preferences_limit")
    if row is None:
        stored = db.exec(
            select(func.count()).where(col(UserPreferences.user_id) == user_id)
        ).one()
        if stored >= MAX_CLIENTS:
            raise ValueError("preferences_limit")
        row = UserPreferences(user_id=user_id, client=client, data=merged)
    row.data = merged
    db.add(row)
    return merged
