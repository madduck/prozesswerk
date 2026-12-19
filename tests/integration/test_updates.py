"""Push run change notices to participants over a real WebSocket."""

import asyncio
import json
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, text
from sqlmodel import Session, select
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosedError

from prozesswerk.api import create_app
from prozesswerk.auth.tokens import issue_access
from prozesswerk.db.definitions import Definition
from prozesswerk.db.identity import Group, GroupMembership, Source, User
from prozesswerk.db.runs import Activation, Run, Task
from prozesswerk.processes import execution

from .test_api import AUTH, NOW, SESSIONS
from .test_server import _serve


@pytest.mark.story("US-DIS-05")
def test_notices_reach_participants_only(
    postgres: Engine, app_database: Engine
) -> None:
    names = ("jane", "ben", "admin")
    users = {name: User(display_name=name) for name in names}
    with Session(app_database, expire_on_commit=False) as db, db.begin():
        db.add_all(users.values())
        db.flush()
        admins = db.exec(select(Group).where(Group.name == "Administrators")).one()
        db.add(
            GroupMembership(
                group_id=admins.id, user_id=users["admin"].id, source=Source.local
            )
        )
        definition = Definition(
            name="checklist",
            version=1,
            bundle_hash="a" * 64,
            deployed_by=users["jane"].id,
            deployed_at=NOW,
        )
        db.add(definition)
        db.flush()
        run = Run(
            definition_id=definition.id,
            starter_id=users["jane"].id,
            status="running",
            head_seq=0,
            started_at=NOW,
        )
        db.add(run)
    app = create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)

    def change(*, commit: bool = True) -> None:
        with Session(app_database) as db, db.begin():
            row = db.get_one(Run, run.id)
            execution._event(db, row, datetime.now(UTC), "RunStarted")
            if not commit:
                db.rollback()

    async def nothing(ws: ClientConnection) -> None:
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(ws.recv(), timeout=0.5)

    async def exercise() -> None:
        async with _serve(app) as host:

            def open_as(name: str):  # type: ignore[no-untyped-def]
                token = issue_access(SESSIONS, users[name].id, run.id, at=NOW)
                return connect(
                    f"ws://{host}/api/v1/updates",
                    additional_headers={"Authorization": f"Bearer {token}"},
                    proxy=None,
                )

            async with (
                open_as("jane") as jane,
                open_as("ben") as ben,
                open_as("admin") as admin,
            ):
                change(commit=False)
                # PostgreSQL sends nothing for a rolled-back transaction.
                await nothing(jane)
                change()
                assert json.loads(await jane.recv()) == {
                    "run_id": str(run.id),
                    "head_seq": 1,
                }
                await nothing(ben)
                # Oversight groups may read every run but get no notices for it.
                await nothing(admin)
                with Session(app_database) as db, db.begin():
                    activation = Activation(
                        run_id=run.id,
                        step_id="check",
                        status="open",
                        actor_slot="checker",
                        completion_expr="one",
                        completion_result=1,
                        activated_at=NOW,
                    )
                    db.add(activation)
                    db.flush()
                    db.add(
                        Task(
                            activation_id=activation.id,
                            actor_id=users["ben"].id,
                            status="waiting",
                            created_seq=1,
                        )
                    )
                change()
                # Access is checked per notice, so a new actor hears the next one.
                assert json.loads(await ben.recv())["head_seq"] == 2
                assert json.loads(await jane.recv())["head_seq"] == 2
                with postgres.connect() as db, db.begin():
                    db.execute(
                        text(
                            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                            " WHERE query = 'LISTEN pw_run'"
                        )
                    )
                for ws in (jane, ben):
                    with pytest.raises(ConnectionClosedError) as closed:
                        await asyncio.wait_for(ws.recv(), timeout=3)
                    assert closed.value.rcvd is not None
                    assert closed.value.rcvd.code == 1012

    asyncio.run(exercise())
