"""Routes for the signed-in person’s own choices (ADR-0118)."""

from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Path, Response
from sqlalchemy import Engine
from sqlmodel import Session

from ..auth.preferences import change_locale, change_preferences, read_preferences
from ..auth.tokens import Access
from ..schemas import LocaleChange, Preferences
from .authentication import Authentication
from .problems import problem_type, problems

Client = Annotated[str, Path(pattern=r"^[a-z][a-z0-9-]{0,62}$")]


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

    @app.get("/api/v1/auth/me/preferences/{client}", responses=problems(401, 422))
    def show_preferences(
        client: Client,
        access: Annotated[Access, Depends(current)],
        response: Response,
    ) -> Preferences:
        response.headers["Cache-Control"] = "no-store"
        with Session(engine) as db:
            return Preferences(read_preferences(db, access.user_id, client))

    @app.patch(
        "/api/v1/auth/me/preferences/{client}", responses=problems(401, 403, 413, 422)
    )
    def set_preferences(
        client: Client,
        body: Preferences,
        access: Annotated[Access, Depends(current)],
        response: Response,
    ) -> Preferences:
        response.headers["Cache-Control"] = "no-store"
        try:
            with Session(engine) as db, db.begin():
                return Preferences(
                    change_preferences(db, access.user_id, client, body.root)
                )
        except LookupError:
            raise HTTPException(401) from None
        except ValueError:
            raise HTTPException(
                422, detail={"type": problem_type("preferences_limit")}
            ) from None
