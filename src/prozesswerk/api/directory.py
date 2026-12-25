"""Designer-readable list of the logins and groups a process can name (ADR-0112)."""

from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Response
from sqlalchemy import Engine
from sqlmodel import Session

from ..auth.directory import list_directory
from ..auth.tokens import Access
from .authentication import Authentication
from .problems import problems
from .schemas import Directory, DirectoryGroup, DirectoryPerson


def register_directory(
    app: FastAPI, engine: Engine, authentication: Authentication
) -> None:
    """Register the list that the process editor offers as choices."""
    current = authentication.current_user

    # shortcut: returns the whole directory in one response, upgrade to keyset paging (ADR-0100) when a deployment has thousands of logins
    @app.get("/api/v1/directory", responses=problems(401, 403, 422))
    def directory(
        response: Response,
        access: Annotated[Access, Depends(current)],
        include_inactive: bool = False,
    ) -> Directory:
        response.headers["Cache-Control"] = "no-store"
        with Session(engine) as db:
            try:
                logins, groups = list_directory(db, access.user_id, include_inactive)
            except PermissionError:
                raise HTTPException(403) from None
            return Directory(
                people=[
                    DirectoryPerson(
                        provider=identity.provider,
                        subject=identity.subject,
                        display_name=user.display_name,
                        is_active=user.is_active,
                    )
                    for identity, user in logins
                ],
                groups=[DirectoryGroup(name=group.name) for group in groups],
            )
