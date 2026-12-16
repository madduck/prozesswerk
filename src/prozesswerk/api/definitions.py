"""Authenticated deployment and catalogue routes."""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import (
    Body,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
)
from sqlalchemy import Engine
from sqlmodel import Session

from ..auth.sessions import RequestConflict
from ..auth.tokens import Access
from ..processes import deployment
from .authentication import Authentication
from .schemas import DefinitionPage, DefinitionView


def register_definitions(
    app: FastAPI,
    engine: Engine,
    authentication: Authentication,
    clock: Callable[[], datetime],
    retention: timedelta,
) -> None:
    """Register versioned definitions with the same credentials as other endpoints."""
    current = authentication.current_user

    @app.post("/api/v1/definitions")
    def upload(
        request: Request,
        response: Response,
        access: Annotated[Access, Depends(current)],
        key: Annotated[UUID, Header(alias="Idempotency-Key")],
        raw: Annotated[bytes, Body(media_type="application/zip")],
    ) -> DefinitionView:
        if request.headers.get("content-type") != "application/zip":
            raise HTTPException(415)
        response.headers["Cache-Control"] = "no-store"
        try:
            with Session(engine) as db, db.begin():
                return deployment.deploy(
                    db, access.user_id, raw, key, clock(), retention
                )
        except PermissionError:
            raise HTTPException(403) from None
        except RequestConflict:
            raise HTTPException(409) from None
        except ValueError:
            raise HTTPException(422) from None

    @app.get("/api/v1/definitions")
    def catalogue(
        response: Response,
        access: Annotated[Access, Depends(current)],
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        cursor: UUID | None = None,
    ) -> DefinitionPage:
        response.headers["Cache-Control"] = "no-store"
        with Session(engine) as db:
            try:
                return deployment.page(db, limit, cursor)
            except ValueError:
                raise HTTPException(422) from None

    @app.get("/api/v1/definitions/{id}")
    def detail(
        id: UUID, response: Response, access: Annotated[Access, Depends(current)]
    ) -> DefinitionView:
        response.headers["Cache-Control"] = "no-store"
        with Session(engine) as db:
            try:
                return deployment.show(db, id)
            except LookupError:
                raise HTTPException(404) from None
