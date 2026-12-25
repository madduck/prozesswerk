"""Choices an account holder makes for themselves (ADR-0118)."""

from uuid import UUID

from sqlmodel import Session

from ..db.identity import User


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
