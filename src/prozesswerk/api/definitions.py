"""Authenticated deployment and catalogue routes."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from io import BytesIO
from typing import Annotated
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile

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
from ..db.definitions import DefinitionAsset
from ..notifications.templates import TemplateError
from ..processes import deployment
from ..processes.bpmn import DefinitionError
from ..processes.bundle import BPMN_MEDIA_TYPES, BundleError, archive_for_upload
from ..processes.participants import UnknownParticipant
from ..schemas import ArchiveProcess, DefinitionPage, DefinitionView
from .authentication import Authentication
from .problems import problem_type, problems


def _archive(request: Request, raw: bytes, base: deployment.Base) -> bytes:
    media_type = request.headers.get("content-type", "")
    # A ZIP already holds every file, so it cannot take any from a base version.
    if isinstance(base, UUID) and media_type not in BPMN_MEDIA_TYPES:
        raise HTTPException(415)
    try:
        return archive_for_upload(media_type, raw)
    except ValueError:
        raise HTTPException(415) from None


@contextmanager
def _rejections() -> Iterator[None]:
    """Report every refusal of an uploaded definition as a problem."""
    try:
        yield
    except PermissionError:
        raise HTTPException(403) from None
    except deployment.UnknownBase:
        raise HTTPException(404) from None
    except RequestConflict as error:
        raise HTTPException(409, detail={"type": problem_type(error.problem)}) from None
    except DefinitionError as error:
        raise HTTPException(
            422,
            detail={
                "type": problem_type(error.code),
                "path": "process.bpmn",
                "element": error.element,
                "element_id": error.element_id,
                "line": error.line,
                "column": error.column,
            },
        ) from None
    except (BundleError, TemplateError) as error:
        raise HTTPException(
            422, detail={"type": problem_type(error.code), "path": error.path}
        ) from None
    except UnknownParticipant as error:
        raise HTTPException(
            422,
            detail={
                "type": problem_type("unknown_participant"),
                "path": "process.bpmn",
                "participant": error.participant,
            },
        ) from None


def register_definitions(
    app: FastAPI,
    engine: Engine,
    authentication: Authentication,
    clock: Callable[[], datetime],
    retention: timedelta,
) -> None:
    """Register versioned definitions with the same credentials as other endpoints."""
    current = authentication.current_user

    @app.post("/api/v1/definitions", responses=problems(401, 403, 404, 409, 415, 422))
    def upload(
        request: Request,
        response: Response,
        access: Annotated[Access, Depends(current)],
        key: Annotated[UUID, Header(alias="Idempotency-Key")],
        raw: Annotated[bytes, Body(media_type="application/zip")],
        base: deployment.Base = None,
    ) -> DefinitionView:
        archive = _archive(request, raw, base)
        response.headers["Cache-Control"] = "no-store"
        with _rejections(), Session(engine) as db, db.begin():
            return deployment.deploy(
                db, access.user_id, archive, key, clock(), retention, base
            )

    @app.post(
        "/api/v1/definitions/validate",
        status_code=204,
        responses=problems(401, 403, 404, 409, 415, 422),
    )
    def validate(
        request: Request,
        access: Annotated[Access, Depends(current)],
        raw: Annotated[bytes, Body(media_type="application/zip")],
        base: deployment.Base = None,
    ) -> None:
        archive = _archive(request, raw, base)
        with _rejections(), Session(engine) as db:
            deployment.validate(db, access.user_id, archive, base)

    @app.post(
        "/api/v1/definitions/archive",
        status_code=204,
        responses=problems(401, 403, 404, 422),
    )
    def archive_process(
        body: ArchiveProcess, access: Annotated[Access, Depends(current)]
    ) -> None:
        with Session(engine) as db, db.begin():
            try:
                deployment.archive(db, access.user_id, body.name, clock())
            except PermissionError:
                raise HTTPException(403) from None
            except LookupError:
                raise HTTPException(404) from None

    @app.get("/api/v1/definitions", responses=problems(401, 422))
    def catalogue(
        response: Response,
        access: Annotated[Access, Depends(current)],
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        cursor: UUID | None = None,
        startable: bool = False,
        archived: bool = False,
    ) -> DefinitionPage:
        response.headers["Cache-Control"] = "no-store"
        with Session(engine) as db:
            try:
                return deployment.page(
                    db,
                    limit,
                    cursor,
                    access.user_id if startable else None,
                    at=clock(),
                    archived=archived,
                )
            except ValueError:
                raise HTTPException(422) from None

    @app.get("/api/v1/definitions/{id}", responses=problems(401, 404, 422))
    def detail(
        id: UUID, response: Response, access: Annotated[Access, Depends(current)]
    ) -> DefinitionView:
        response.headers["Cache-Control"] = "no-store"
        with Session(engine) as db:
            try:
                return deployment.show(db, id, access.user_id, at=clock())
            except LookupError:
                raise HTTPException(404) from None

    def stored_files(access: Access, id: UUID) -> list[DefinitionAsset]:
        with Session(engine) as db:
            try:
                return deployment.bundle_files(db, access.user_id, id)
            except PermissionError:
                raise HTTPException(403) from None
            except LookupError:
                raise HTTPException(404) from None

    @app.get("/api/v1/definitions/{id}/bundle", responses=problems(401, 403, 404, 422))
    def bundle(id: UUID, access: Annotated[Access, Depends(current)]) -> Response:
        archive = BytesIO()
        with ZipFile(archive, "w", ZIP_DEFLATED) as zipped:
            for stored in stored_files(access, id):
                zipped.writestr(stored.path, stored.content)
        return Response(
            archive.getvalue(),
            media_type="application/zip",
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="definition-{id}.zip"',
            },
        )

    @app.get("/api/v1/definitions/{id}/xml", responses=problems(401, 404, 422))
    def process(id: UUID, _: Annotated[Access, Depends(current)]) -> Response:
        # Every signed-in reader may see the process (ADR-0137).
        with Session(engine) as db:
            try:
                process_file = deployment.process_xml(db, id)
            except LookupError:
                raise HTTPException(404) from None
        return Response(
            process_file,
            media_type="application/xml",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )
