"""Routes for the signed-in person’s own choices (ADR-0118)."""

from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import Engine
from sqlmodel import Session

from ..auth.preferences import change_locale
from ..auth.tokens import Access
from ..schemas import LocaleChange
from .authentication import Authentication
from .problems import problems


def register_preferences(
    app: FastAPI, engine: Engine, authentication: Authentication
) -> None:
    """Register routes that only ever act on the caller’s own account."""
    current = authentication.current_user

    @app.put(
        "/api/v1/auth/me/locale", status_code=204, responses=problems(401, 403, 422)
    )
    def set_locale(
        body: LocaleChange, access: Annotated[Access, Depends(current)]
    ) -> None:
        with Session(engine) as db, db.begin():
            try:
                change_locale(db, access.user_id, body.locale)
            except LookupError:
                raise HTTPException(401) from None
