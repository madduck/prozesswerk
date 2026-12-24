"""Check a definition before deploying it."""

import asyncio
from io import BytesIO
from uuid import UUID, uuid4
from zipfile import ZipFile

import httpx2
import pytest
from sqlalchemy import Engine
from sqlmodel import Session, func, select

from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.auth.tokens import issue_access
from prozesswerk.db.definitions import Definition

from .test_api import CREDS, HEADERS, NOW, SESSIONS, _transport
from .test_cli_auth import DRAFT

BPMN = "application/bpmn+xml"
ZIP = "application/zip"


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
        media_type: str = BPMN,
    ) -> httpx2.Response:
        async def send() -> httpx2.Response:
            async with httpx2.AsyncClient(
                transport=_transport(self.engine),
                base_url="https://example.org/api/v1/",
                headers={
                    **HEADERS,
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": media_type,
                    "Idempotency-Key": str(uuid4()),
                },
            ) as http:
                return await http.post(path, content=body)

        return asyncio.run(send())


@pytest.fixture
def editor(app_database: Engine) -> Editor:
    with Session(app_database) as db, db.begin():
        return Editor(app_database, bootstrap(db, "jane", CREDS["password"], at=NOW))


def _versions(engine: Engine) -> int:
    with Session(engine) as db:
        return db.exec(select(func.count()).select_from(Definition)).one()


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
