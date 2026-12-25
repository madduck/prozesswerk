"""Designer-readable list of the logins and groups a process can name (ADR-0114)."""

from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Response
from sqlalchemy import Engine
from sqlmodel import Session

from ..auth.directory import list_directory
from ..auth.tokens import Access
from ..db.identity import Identity, User
from ..schemas import Directory, DirectoryGroup, DirectoryPerson
from .authentication import Authentication
from .problems import problems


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
                people=[_login(identity, user) for identity, user in logins],
                groups=[
                    DirectoryGroup(
                        name=group.name,
                        members=[_login(identity, user) for identity, user in members],
                    )
                    for group, members in groups
                ],
            )


def _login(identity: Identity, user: User) -> DirectoryPerson:
    """Show a login by its reference and the display name of its account."""
    return DirectoryPerson(
        provider=identity.provider,
        subject=identity.subject,
        display_name=user.display_name,
        is_active=user.is_active,
    )
