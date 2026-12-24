"""Edit a deployed definition from a base version, and check it before deploying."""

import asyncio
from io import BytesIO
from uuid import UUID, uuid4
from zipfile import ZipFile

import httpx2
import pytest
from sqlalchemy import Engine
from sqlmodel import Session, func, select

from prozesswerk.api.problems import problem_type
from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.auth.tokens import issue_access
from prozesswerk.db.definitions import Definition, DefinitionAsset

from .test_api import CREDS, HEADERS, NOW, SESSIONS, _transport
from .test_cli_auth import DRAFT

BPMN = "application/bpmn+xml"
ZIP = "application/zip"
EDITED = DRAFT.replace(b'<userTask id="write">', b'<userTask id="write" name="Write">')


def _zip(xml: bytes) -> bytes:
    archive = BytesIO()
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("process.bpmn", xml)
        bundle.writestr("templates/message.txt", "Done")
        bundle.writestr("assets/logo", b"\x00\xff")
    return archive.getvalue()


class Editor:
    """Send definition requests as one account."""

    def __init__(self, engine: Engine, user: UUID) -> None:
        self.engine = engine
        self.token = issue_access(SESSIONS, user, uuid4(), at=NOW)

    def post(
        self,
        path: str,
        body: bytes,
        base: object = None,
        media_type: str = BPMN,
        key: UUID | None = None,
    ) -> httpx2.Response:
        async def send() -> httpx2.Response:
            async with httpx2.AsyncClient(
                transport=_transport(self.engine),
                base_url="https://example.org/api/v1/",
                headers={
                    **HEADERS,
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": media_type,
                    "Idempotency-Key": str(key or uuid4()),
                },
            ) as http:
                params = {} if base is None else {"base": str(base)}
                return await http.post(path, content=body, params=params)

        return asyncio.run(send())


@pytest.fixture
def editor(app_database: Engine) -> Editor:
    with Session(app_database) as db, db.begin():
        return Editor(app_database, bootstrap(db, "jane", CREDS["password"], at=NOW))


def _versions(engine: Engine) -> int:
    with Session(engine) as db:
        return db.exec(select(func.count()).select_from(Definition)).one()


def _files(engine: Engine, definition: str) -> dict[str, bytes]:
    with Session(engine) as db:
        return {
            row.path: row.content
            for row in db.exec(
                select(DefinitionAsset).where(
                    DefinitionAsset.definition_id == UUID(definition)
                )
            )
        }


def _refused(response: httpx2.Response, status: int, problem: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["type"] == problem_type(problem)


def test_edit_keeps_other_files_and_refuses_stale_edits(editor: Editor) -> None:
    first = editor.post("definitions", _zip(DRAFT), media_type=ZIP).json()
    key = uuid4()
    edited = editor.post("definitions", EDITED, first["id"], key=key)
    assert edited.status_code == 200, edited.text
    second = edited.json()
    assert second["version"] == 2
    assert _files(editor.engine, second["id"]) == {
        "process.bpmn": EDITED,
        "templates/message.txt": b"Done",
        "assets/logo": b"\x00\xff",
    }

    other = EDITED.replace(b"Write", b"Compose")
    for path in ("definitions", "definitions/validate"):
        _refused(editor.post(path, other, first["id"]), 409, "base_superseded")
    # A retry after success reports the result, although its base is now old.
    assert editor.post("definitions", EDITED, first["id"], key=key).json() == second
    assert editor.post("definitions", EDITED, second["id"]).json() == second
    assert _versions(editor.engine) == 2


@pytest.mark.parametrize("path", ["definitions", "definitions/validate"])
def test_base_checks(editor: Editor, path: str) -> None:
    first = editor.post("definitions", DRAFT, "none")
    assert first.status_code == 200, first.text
    base = first.json()["id"]

    _refused(editor.post(path, EDITED, "none"), 409, "process_exists")
    renamed = DRAFT.replace(b'name="Draft"', b'name="Other"')
    response = editor.post(path, renamed, base)
    _refused(response, 422, "process_renamed")
    assert response.json()["element_id"] == "draft"
    assert editor.post(path, DRAFT, uuid4()).status_code == 404
    assert editor.post(path, DRAFT, "newest").status_code == 422
    # A ZIP already holds every file, so there is nothing to take from a base.
    assert editor.post(path, _zip(DRAFT), base, ZIP).status_code == 415
    assert _versions(editor.engine) == 1


def test_validate_finds_what_deploy_finds_and_stores_nothing(editor: Editor) -> None:
    def check(body: bytes, media_type: str = BPMN) -> httpx2.Response:
        return editor.post("definitions/validate", body, media_type=media_type)

    for body, media_type in [(DRAFT, BPMN), (_zip(DRAFT), ZIP)]:
        valid = check(body, media_type)
        assert (valid.status_code, valid.content) == (204, b"")
    for body, media_type in [
        (b"<definitions", BPMN),
        (DRAFT.replace(b"userTask", b"scriptTask"), BPMN),
        (DRAFT.replace(b'person="jane"', b'person="unknown"'), BPMN),
        (b"x", ZIP),
    ]:
        found = check(body, media_type)
        assert found.status_code == 422
        deployed = editor.post("definitions", body, media_type=media_type)
        assert found.json() == deployed.json()
    # Validation accepts the same upload size as deployment.
    assert check(DRAFT + b" " * 2_000_000).status_code == 204
    assert check(b"x" * (5 * 1024 * 1024 + 1)).status_code == 413
    assert check(DRAFT, "text/plain").status_code == 415
    assert _versions(editor.engine) == 0
    outsider = Editor(editor.engine, uuid4())
    assert outsider.post("definitions/validate", DRAFT).status_code == 403
