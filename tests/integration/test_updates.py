"""Push run change notices to participants over a real WebSocket."""

import asyncio
import json
from datetime import timedelta
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest
from sqlalchemy import Engine, text
from sqlmodel import Session, select
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosedError

from prozesswerk.api import create_app
from prozesswerk.auth.tokens import Access, issue_access
from prozesswerk.db.identity import Group, GroupMembership, Identity, Source, User
from prozesswerk.processes import deployment, execution, queries

from .test_api import AUTH, NOW, SESSIONS
from .test_server import _serve


@pytest.mark.story("US-DIS-05")
def test_notices_reach_participants_only(
    postgres: Engine, app_database: Engine
) -> None:
    names = ("jane", "ben", "joe", "alice", "emily", "admin")
    users = {name: User(display_name=name) for name in names}
    with Session(app_database, expire_on_commit=False) as db, db.begin():
        db.add_all(users.values())
        designers, finance = Group(name="Designers"), Group(name="Finance")
        db.add_all([designers, finance])
        db.flush()
        admins = db.exec(select(Group).where(Group.name == "Administrators")).one()
        for name, user in users.items():
            db.add(Identity(user_id=user.id, provider="local", subject=name))
        for group, name in [(designers, "jane"), (finance, "ben"), (admins, "admin")]:
            db.add(
                GroupMembership(
                    group_id=group.id, user_id=users[name].id, source=Source.local
                )
            )
        raw = BytesIO()
        with ZipFile(raw, "w") as bundle:
            bundle.write("examples/team-signoff/bundle/process.bpmn", "process.bpmn")
        definition = deployment.deploy(
            db, users["jane"].id, raw.getvalue(), uuid4(), NOW, timedelta(hours=1)
        )
    jane = Access(users["jane"].id, uuid4(), NOW + timedelta(minutes=5))
    app = create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)

    def submit_draft(*, commit: bool) -> None:
        with Session(app_database) as db, db.begin():
            (task,) = queries.tasks(db, jane.user_id, 10, None).items
            execution.submit(db, task.id, jane, task.head_seq, {"summary": "x"}, NOW)
            if not commit:
                db.rollback()

    async def latest(ws: ClientConnection, head_seq: int) -> None:
        """Read notices until the given revision arrives."""
        while json.loads(await ws.recv())["head_seq"] < head_seq:
            pass

    async def nothing(ws: ClientConnection) -> None:
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(ws.recv(), timeout=0.5)

    async def exercise() -> None:
        async with _serve(app) as host:

            def open_as(name: str):  # type: ignore[no-untyped-def]
                token = issue_access(SESSIONS, users[name].id, uuid4(), at=NOW)
                return connect(
                    f"ws://{host}/api/v1/updates",
                    additional_headers={"Authorization": f"Bearer {token}"},
                    proxy=None,
                )

            async with (
                open_as("jane") as starter,
                open_as("ben") as ben,
                open_as("admin") as admin,
            ):
                with Session(app_database) as db, db.begin():
                    run = execution.start(db, definition.id, jane, NOW)
                    run_id, started = run.id, run.head_seq
                first = json.loads(await starter.recv())
                assert first == {"run_id": str(run_id), "head_seq": 1}
                await latest(starter, started)
                await nothing(ben)
                # Oversight groups may read every run but get no notices for it.
                await nothing(admin)
                submit_draft(commit=False)
                # PostgreSQL sends nothing for a rolled-back transaction.
                await nothing(starter)
                submit_draft(commit=True)
                # Access is checked per notice, so the new sign-off actor hears it.
                assert json.loads(await ben.recv())["head_seq"] > started
                await latest(starter, started + 1)
                await nothing(admin)
                with postgres.connect() as db, db.begin():
                    db.execute(
                        text(
                            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                            " WHERE query = 'LISTEN pw_run'"
                        )
                    )
                for ws in (starter, ben, admin):
                    with pytest.raises(ConnectionClosedError) as closed:
                        while True:
                            await asyncio.wait_for(ws.recv(), timeout=3)
                    assert closed.value.rcvd is not None
                    assert closed.value.rcvd.code == 1012

    asyncio.run(exercise())
