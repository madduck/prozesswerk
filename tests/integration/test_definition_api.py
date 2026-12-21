"""Exercise deployment permissions and request boundaries through ASGI."""

import asyncio
from io import BytesIO
from random import Random
from uuid import uuid4
from zipfile import ZipFile

import httpx2
from sqlalchemy import Engine
from sqlmodel import Session

from prozesswerk.api.problems import problem_type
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
            bad = await client.post("definitions", content=b"x")
            assert bad.status_code == 422
            assert bad.json()["type"] == problem_type("invalid_archive")
            for xml, code in [
                (DRAFT.replace(b"userTask", b"scriptTask"), "unsupported_element"),
                (
                    DRAFT.replace(b'person="jane"', b'person="unknown"'),
                    "unknown_participant",
                ),
            ]:
                archive = BytesIO()
                with ZipFile(archive, "w") as bundle:
                    bundle.writestr("process.bpmn", xml)
                failed = await client.post("definitions", content=archive.getvalue())
                assert failed.status_code == 422
                problem = failed.json()
                assert problem["type"] == problem_type(code)
                assert problem["path"] == "process.bpmn"
                if code == "unsupported_element":
                    assert problem["element"] == "scriptTask"
                    assert problem["line"] == 10 and problem["column"] == 5
                else:
                    assert problem["participant"] == "author"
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
                if status == 409:
                    assert response.json()["type"] == problem_type(
                        "idempotency_conflict"
                    )

    asyncio.run(exercise())


def test_plain_bpmn_upload(app_database: Engine) -> None:
    with Session(app_database) as db, db.begin():
        actor = bootstrap(db, "jane", CREDS["password"], at=NOW)
        designers = Group(name="Designers")
        db.add(designers)
        db.flush()
        db.add(
            GroupMembership(group_id=designers.id, user_id=actor, source=Source.local)
        )
    token = issue_access(SESSIONS, actor, uuid4(), at=NOW)
    headers = {
        **HEADERS,
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": str(uuid4()),
    }

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=_transport(app_database),
            base_url="https://example.org/api/v1/",
            headers=headers,
        ) as client:
            plain = await client.post(
                "definitions",
                content=DRAFT,
                headers={"Content-Type": "application/bpmn+xml"},
            )
            assert plain.status_code == 200
            archive = BytesIO()
            with ZipFile(archive, "w") as bundle:
                bundle.writestr("process.bpmn", DRAFT)
            zipped = await client.post(
                "definitions",
                content=archive.getvalue(),
                headers={
                    "Content-Type": "application/zip",
                    "Idempotency-Key": str(uuid4()),
                },
            )
            assert zipped.status_code == 200
            assert zipped.json()["id"] == plain.json()["id"]
            for media_type in ["application/xml", "text/xml"]:
                again = await client.post(
                    "definitions",
                    content=DRAFT,
                    headers={
                        "Content-Type": media_type,
                        "Idempotency-Key": str(uuid4()),
                    },
                )
                assert again.json()["id"] == plain.json()["id"]
            broken = await client.post(
                "definitions",
                content=b"<definitions",
                headers={
                    "Content-Type": "application/bpmn+xml",
                    "Idempotency-Key": str(uuid4()),
                },
            )
            assert broken.status_code == 422
            # Random bytes do not deflate, so the wrapped ZIP passes 5 MiB.
            wrapped_over = await client.post(
                "definitions",
                content=Random(0).randbytes(5 * 1024 * 1024 - 64),
                headers={
                    "Content-Type": "application/bpmn+xml",
                    "Idempotency-Key": str(uuid4()),
                },
            )
            assert wrapped_over.status_code == 422
            problem = wrapped_over.json()
            assert problem["type"] == problem_type("bundle_too_large")
            refused = await client.post(
                "definitions", content=DRAFT, headers={"Content-Type": "text/plain"}
            )
            assert refused.status_code == 415

    asyncio.run(exercise())
