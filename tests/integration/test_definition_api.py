"""Exercise deployment permissions and request boundaries through ASGI."""

import asyncio
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import httpx2
from sqlalchemy import Engine
from sqlmodel import Session

from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.auth.tokens import issue_access
from prozesswerk.db.identity import Group, GroupMembership, Source

from .test_api import CREDS, HEADERS, NOW, SESSIONS, _transport
from .test_cli_auth import DRAFT


def test_deployment_boundaries(app_database: Engine) -> None:
    with Session(app_database) as db, db.begin():
        actor = bootstrap(db, "jane", CREDS["password"], at=NOW)
    token = issue_access(SESSIONS, actor, uuid4(), at=NOW)
    headers = {
        **HEADERS,
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/zip",
        "Idempotency-Key": str(uuid4()),
    }

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=_transport(app_database),
            base_url="https://example.org/api/v1/",
            headers=headers,
        ) as client:
            assert (await client.post("definitions", content=b"x")).status_code == 403
            with Session(app_database) as db, db.begin():
                designers = Group(name="Designers")
                db.add(designers)
                db.flush()
                db.add(
                    GroupMembership(
                        group_id=designers.id, user_id=actor, source=Source.local
                    )
                )
            assert (
                await client.post(
                    "definitions", content=b"x", headers={"Content-Type": "text/plain"}
                )
            ).status_code == 415
            assert (await client.post("definitions", content=b"x")).status_code == 422
            assert (
                await client.post("definitions", content=b"x" * (5 * 1024 * 1024 + 1))
            ).status_code == 413
            assert (await client.get(f"definitions/{uuid4()}")).status_code == 404
            assert (
                await client.get(f"definitions?cursor={uuid4()}")
            ).status_code == 422
            for name, status in [("Draft", 200), ("Draft", 200), ("Another", 409)]:
                archive = BytesIO()
                with ZipFile(archive, "w") as bundle:
                    bundle.writestr(
                        "process.bpmn", DRAFT.replace(b"Draft", name.encode())
                    )
                response = await client.post("definitions", content=archive.getvalue())
                assert response.status_code == status
                assert response.headers["cache-control"] == "no-store"

    asyncio.run(exercise())
