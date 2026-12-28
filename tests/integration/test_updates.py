"""Push run change notices over a real WebSocket (ADR-0072, ADR-0091)."""

import asyncio
import json
import threading
from collections.abc import Sequence
from datetime import timedelta
from io import BytesIO
from uuid import UUID, uuid4
from zipfile import ZipFile

import pytest
from sqlalchemy import Engine, text
from sqlmodel import Session, col, select
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosedError

from prozesswerk.api import create_app
from prozesswerk.auth.tokens import Access, issue_access
from prozesswerk.db.definitions import Definition
from prozesswerk.db.identity import Group, GroupMembership, Identity, Source, User
from prozesswerk.processes import deployment, execution, notices, queries
from prozesswerk.schemas import RunNotice

from .test_api import AUTH, NOW, SESSIONS
from .test_participant_selection import _bundle
from .test_server import _serve


def _deploy_signoff(db: Session, deployer: User) -> Definition:
    raw = BytesIO()
    with ZipFile(raw, "w") as bundle:
        bundle.write("examples/team-signoff/bundle/process.bpmn", "process.bpmn")
    return deployment.deploy(
        db, deployer.id, raw.getvalue(), uuid4(), NOW, timedelta(hours=1)
    )


def _connect(host: str, user_id: UUID) -> connect:
    token = issue_access(SESSIONS, user_id, uuid4(), at=NOW)
    return connect(
        f"ws://{host}/api/v1/updates",
        additional_headers={"Authorization": f"Bearer {token}"},
        proxy=None,
    )


async def _latest(ws: ClientConnection, head_seq: int) -> None:
    """Read notices until the given revision arrives; fail if one never does."""
    seen = 0
    while seen < head_seq:
        seen = json.loads(await asyncio.wait_for(ws.recv(), timeout=3))["head_seq"]


async def _nothing(ws: ClientConnection) -> None:
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(ws.recv(), timeout=0.5)


async def _lose_listeners(
    postgres: Engine, sockets: Sequence[ClientConnection]
) -> None:
    """Drop this test's listeners; each socket must then close with code 1012."""
    with postgres.connect() as db, db.begin():
        db.execute(
            text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                " WHERE query = 'LISTEN pw_run' AND datname = :name"
            ),
            {"name": f"{postgres.url.database}_app"},
        )
    for ws in sockets:
        with pytest.raises(ConnectionClosedError) as closed:
            while True:
                await asyncio.wait_for(ws.recv(), timeout=3)
        assert closed.value.rcvd is not None
        assert closed.value.rcvd.code == 1012


@pytest.mark.story("US-DIS-05")
def test_notices_reach_participants_and_oversight_only(
    postgres: Engine, app_database: Engine
) -> None:
    # Joe, Alice and Emily are declared for steps ahead (ADR-0106); the stranger is not.
    names = ("jane", "ben", "joe", "alice", "emily", "admin", "audrey", "stranger")
    users = {name: User(display_name=name) for name in names}
    with Session(app_database, expire_on_commit=False) as db, db.begin():
        db.add_all(users.values())
        designers, finance = Group(name="Designers"), Group(name="Finance")
        auditors = Group(name="Auditors")
        db.add_all([designers, finance, auditors])
        db.flush()
        admins = db.exec(select(Group).where(Group.name == "Administrators")).one()
        for name, user in users.items():
            db.add(Identity(user_id=user.id, provider="local", subject=name))
        for group, name in [
            (designers, "jane"),
            (finance, "ben"),
            (admins, "admin"),
            (auditors, "audrey"),
        ]:
            db.add(
                GroupMembership(
                    group_id=group.id, user_id=users[name].id, source=Source.local
                )
            )
        definition = _deploy_signoff(db, users["jane"])
    jane = Access(users["jane"].id, uuid4(), NOW + timedelta(minutes=5))
    app = create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)

    def submit_draft(*, commit: bool) -> None:
        with Session(app_database) as db, db.begin():
            (task,) = queries.tasks(db, jane.user_id, 10, None).items
            execution.submit(db, task.id, jane, task.head_seq, {"summary": "x"}, NOW)
            if not commit:
                db.rollback()

    async def exercise() -> None:
        async with (
            _serve(app) as host,
            _connect(host, users["jane"].id) as starter,
            _connect(host, users["ben"].id) as ben,
            _connect(host, users["admin"].id) as admin,
            _connect(host, users["audrey"].id) as audrey,
            _connect(host, users["stranger"].id) as stranger,
        ):
            with Session(app_database, expire_on_commit=False) as db, db.begin():
                run = execution.start(db, definition.id, jane, NOW)
                run_id, started = run.id, run.head_seq
            first = json.loads(await starter.recv())
            assert first == {"run_id": str(run_id), "head_seq": 1}
            await _latest(starter, started)
            # Ben is in Finance, so he is declared for the sign-off step ahead (ADR-0106).
            await _latest(ben, started)
            # Oversight users get notices for runs they never touched.
            await _latest(admin, started)
            await _latest(audrey, started)
            await _nothing(stranger)
            submit_draft(commit=False)
            # PostgreSQL sends nothing for a rolled-back transaction.
            await _nothing(starter)
            await _nothing(admin)
            await _nothing(audrey)
            submit_draft(commit=True)
            # Access is checked per notice, so the new sign-off actor hears it.
            assert json.loads(await ben.recv())["head_seq"] > started
            await _latest(starter, started + 1)
            await _latest(admin, started + 1)
            await _latest(audrey, started + 1)
            await _nothing(stranger)
            await _lose_listeners(postgres, (starter, ben, admin, audrey, stranger))

    asyncio.run(exercise())


@pytest.mark.story("US-DIS-05")
def test_lost_oversight_ends_notices_for_other_runs(
    postgres: Engine, app_database: Engine
) -> None:
    names = ("jane", "carol", "joe", "alice", "emily")
    users = {name: User(display_name=name) for name in names}
    jane, carol = users["jane"], users["carol"]
    with Session(app_database, expire_on_commit=False) as db, db.begin():
        db.add_all(users.values())
        designers = Group(name="Designers")
        auditors, finance = Group(name="Auditors"), Group(name="Finance")
        db.add_all([designers, auditors, finance])
        db.flush()
        for name, user in users.items():
            db.add(Identity(user_id=user.id, provider="local", subject=name))
        # Carol is the only Finance member, so she is the sign-off actor on a run.
        for group, user in [(designers, jane), (auditors, carol), (finance, carol)]:
            db.add(
                GroupMembership(group_id=group.id, user_id=user.id, source=Source.local)
            )
        definition = _deploy_signoff(db, jane)
    jane_access = Access(jane.id, uuid4(), NOW + timedelta(minutes=5))
    carol_access = Access(carol.id, uuid4(), NOW + timedelta(minutes=5))
    app = create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)

    def start() -> UUID:
        with Session(app_database) as db, db.begin():
            return execution.start(db, definition.id, jane_access, NOW).id

    def act(access: Access, run_id: UUID, data: dict[str, object]) -> int:
        """Submit the user's open task in the run and return the new head."""
        with Session(app_database) as db, db.begin():
            (task,) = queries.tasks(db, access.user_id, 10, None, run_id).items
            return execution.submit(
                db, task.id, access, task.head_seq, data, NOW
            ).head_seq

    def remove_grants() -> None:
        """Drop Carol's auditor and Finance grants, so no rule shows her the run."""
        with Session(app_database) as db, db.begin():
            for membership in db.exec(
                select(GroupMembership)
                .join(Group)
                .where(
                    GroupMembership.user_id == carol.id,
                    col(Group.name).in_(["Auditors", "Finance"]),
                )
            ).all():
                db.delete(membership)

    def join_finance() -> None:
        with Session(app_database) as db, db.begin():
            finance_group = db.exec(select(Group).where(Group.name == "Finance")).one()
            db.add(
                GroupMembership(
                    group_id=finance_group.id, user_id=carol.id, source=Source.local
                )
            )

    async def exercise() -> None:
        async with (
            _serve(app) as host,
            _connect(host, jane.id) as starter,
            _connect(host, carol.id) as carol_ws,
        ):
            first = start()
            # While Carol is an auditor, she gets notices for runs she is not in.
            await _latest(carol_ws, 1)
            assert json.loads(await starter.recv())["run_id"] == str(first)
            draft_head = act(jane_access, first, {"summary": "x"})
            await _latest(carol_ws, draft_head)

            remove_grants()

            other = start()
            # Carol is no longer an auditor or in Finance, so she takes no part in the second run.
            await _nothing(carol_ws)
            # Joining Finance before the sign-off opens makes her its actor, so she hears it.
            join_finance()
            other_head = act(jane_access, other, {"summary": "y"})
            await _latest(carol_ws, other_head)

            # Carol still takes part in the first run and keeps its notices.
            signed_head = act(carol_access, first, {})
            await _latest(carol_ws, signed_head)
            await _lose_listeners(postgres, (starter, carol_ws))

    asyncio.run(exercise())


@pytest.mark.story("US-DIS-01")
def test_named_people_hear_about_the_run(
    postgres: Engine, app_database: Engine
) -> None:
    """A person named in a form hears about the run; a stranger does not."""
    names = ("jane", "ben", "emily", "joe", "admin")
    users = {name: User(display_name=name) for name in names}
    with Session(app_database, expire_on_commit=False) as db, db.begin():
        db.add_all(users.values())
        designers, finance = Group(name="Designers"), Group(name="Finance")
        db.add_all([designers, finance])
        db.flush()
        admins = db.exec(select(Group).where(Group.name == "Administrators")).one()
        for name, user in users.items():
            db.add(Identity(user_id=user.id, provider="local", subject=name))
        db.add(
            GroupMembership(
                group_id=designers.id, user_id=users["jane"].id, source=Source.local
            )
        )
        for name in ("jane", "ben", "emily"):
            db.add(
                GroupMembership(
                    group_id=finance.id, user_id=users[name].id, source=Source.local
                )
            )
        db.add(
            GroupMembership(
                group_id=admins.id, user_id=users["admin"].id, source=Source.local
            )
        )
        definition = deployment.deploy(
            db, users["jane"].id, _bundle(), uuid4(), NOW, timedelta(hours=1)
        )
    ben = Access(users["ben"].id, uuid4(), NOW + timedelta(minutes=5))
    app = create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)
    chosen = {
        "people": [str(users[n].id) for n in ("ben", "jane", "emily")],
        "lead": str(users["jane"].id),
    }

    def name_people() -> None:
        with Session(app_database) as db, db.begin():
            (task,) = queries.tasks(db, ben.user_id, 10, None).items
            execution.submit(db, task.id, ben, task.head_seq, chosen, NOW)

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
                open_as("ben") as ben_ws,
                open_as("emily") as emily,
                open_as("joe") as joe,
            ):
                with Session(app_database) as db, db.begin():
                    started = execution.start(db, definition.id, ben, NOW).head_seq
                # Emily is in Finance, so she is declared for the step ahead (ADR-0106).
                await _latest(emily, started)
                await nothing(joe)
                name_people()
                assert json.loads(await emily.recv())["head_seq"] > started
                await nothing(joe)
                with postgres.connect() as db, db.begin():
                    db.execute(
                        text(
                            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                            " WHERE query = 'LISTEN pw_run' AND datname = :name"
                        ),
                        {"name": app_database.url.database},
                    )
                for ws in (ben_ws, emily, joe):
                    with pytest.raises(ConnectionClosedError) as closed:
                        while True:
                            await asyncio.wait_for(ws.recv(), timeout=3)
                    assert closed.value.rcvd is not None
                    assert closed.value.rcvd.code == 1012

    asyncio.run(exercise())


def _listeners(postgres: Engine) -> int:
    with postgres.connect() as db:
        return db.execute(
            text(
                "SELECT count(*) FROM pg_stat_activity"
                " WHERE query = 'LISTEN pw_run' AND datname = :name"
            ),
            {"name": f"{postgres.url.database}_app"},
        ).scalar_one()


def test_closed_socket_frees_its_database_connection(
    postgres: Engine, app_database: Engine
) -> None:
    app = create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)

    async def exercise() -> None:
        async with _serve(app) as host, _connect(host, uuid4()) as staying:
            async with _connect(host, uuid4()) as leaving:
                # The server ignores what a client sends, and stays connected.
                await leaving.send("text")
                await leaving.send(b"bytes")
                await _nothing(leaving)
                assert _listeners(postgres) == 2
            async with asyncio.timeout(3):
                while _listeners(postgres) > 1:
                    await asyncio.sleep(0.05)
            # Only the socket that closed lost its listener.
            await _nothing(staying)
            assert _listeners(postgres) == 1

    asyncio.run(exercise())


def test_leaving_while_a_notice_arrives_frees_the_connection(
    postgres: Engine, app_database: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stream is then stopped halfway through a notice, not while it waits."""
    checking, left = threading.Event(), threading.Event()

    def notified(*_: object) -> bool:
        checking.set()
        return left.wait(3)

    monkeypatch.setattr(queries, "notified", notified)
    app = create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)

    async def exercise() -> None:
        async with _serve(app) as host:
            async with _connect(host, uuid4()):
                with Session(app_database) as db, db.begin():
                    notices.notify(db, RunNotice(run_id=uuid4(), head_seq=1))
                assert await asyncio.to_thread(checking.wait, 3)
            # The server has to see that the client left before the check ends.
            await asyncio.sleep(0.2)
            left.set()
            async with asyncio.timeout(3):
                while _listeners(postgres) > 0:
                    await asyncio.sleep(0.05)

    asyncio.run(exercise())


def test_server_stops_while_a_socket_is_open(
    postgres: Engine, app_database: Engine
) -> None:
    app = create_app(app_database, AUTH, SESSIONS, clock=lambda: NOW)

    async def exercise() -> None:
        async with _serve(app) as host:
            ws = await _connect(host, uuid4())
        # `_serve` waits for the server and fails if it does not stop.
        with pytest.raises(ConnectionClosedError) as closed:
            await asyncio.wait_for(ws.recv(), timeout=3)
        assert closed.value.rcvd is not None
        assert closed.value.rcvd.code == 1012
        assert _listeners(postgres) == 0

    asyncio.run(exercise())
