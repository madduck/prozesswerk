"""Checklist commands and authorised views."""

import asyncio
import json
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Annotated
from uuid import UUID

from fastapi import (
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Response,
    WebSocket,
)
from fastapi.exceptions import RequestValidationError
from sqlalchemy import Engine, func
from sqlmodel import Session, select
from starlette.concurrency import run_in_threadpool

from ..auth.administration import require_admin
from ..auth.sessions import RequestConflict
from ..auth.tokens import Access
from ..db.runs import CommandReceipt, Run
from ..processes import execution, notices, queries
from ..processes.deliverables import (
    ReaderUnavailable,
    deliverables,
    previous_answers,
)
from ..schemas import (
    CancelRun,
    CloseVote,
    Deliverables,
    EventPage,
    OpenVotePage,
    RenameRun,
    ReplayReport,
    RevertRun,
    RunPage,
    RunProgress,
    RunStatus,
    RunTaskList,
    RunView,
    StartRun,
    Submission,
    TaskPage,
    TaskView,
    UndoRevert,
)
from .authentication import Authentication
from .problems import problem_type, problems

Limit = Annotated[int, Query(ge=1, le=200)]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]


def _receipted(
    db: Session,
    access: Access,
    key: UUID,
    operation: str,
    digest: bytes,
    at: datetime,
    retention: timedelta,
    act: Callable[[], Run],
) -> RunView:
    """Run a command once per key, and give its retries the first response."""
    identity = (access.user_id, operation, key)
    db.exec(select(func.pg_advisory_xact_lock(func.hashtext(f"command:{identity}"))))
    previous = db.get(CommandReceipt, identity)
    if previous is not None and previous.expires_at > at:
        if previous.fingerprint != digest:
            raise RequestConflict
        return RunView.model_validate(previous.result)
    run = act()
    db.flush()
    view = queries.run_detail(db, access.user_id, run.id)
    db.merge(
        CommandReceipt(
            actor_id=access.user_id,
            operation=operation,
            key=key,
            fingerprint=digest,
            result=view.model_dump(mode="json"),
            expires_at=at + retention,
        )
    )
    return view


def _command(
    db: Session,
    access: Access,
    key: UUID,
    body: StartRun | Submission,
    at: datetime,
    retention: timedelta,
    task_id: UUID | None = None,
) -> RunView:
    operation = "start" if isinstance(body, StartRun) else "submit"
    request = json.dumps(body.model_dump(mode="json"), sort_keys=True, allow_nan=False)
    digest = sha256(f"{task_id}:{request}".encode()).digest()

    def act() -> Run:
        if isinstance(body, StartRun):
            return execution.start(
                db, body.definition_id, access, at, body.kickoff, body.name
            )
        assert task_id is not None
        return execution.submit(
            db,
            task_id,
            access,
            body.head_seq,
            body.data,
            at,
            reason=body.reason,
            choice=body.choice,
        )

    return _receipted(db, access, key, operation, digest, at, retention, act)


def register_work(
    app: FastAPI,
    engine: Engine,
    authentication: Authentication,
    clock: Callable[[], datetime],
    retention: timedelta,
    data_engine: Engine | None,
) -> None:
    """Use one transaction for each command and its retry result."""

    def transaction(response: Response) -> Iterator[Session]:
        response.headers["Cache-Control"] = "no-store"
        try:
            with Session(engine) as db, db.begin():
                yield db
        except ReaderUnavailable:
            raise HTTPException(503) from None
        except PermissionError:
            raise HTTPException(403) from None
        except LookupError:
            raise HTTPException(404) from None
        except RequestConflict as error:
            raise HTTPException(
                409, detail={"type": problem_type(error.problem)}
            ) from None
        except execution.InvalidSubmission as error:
            raise RequestValidationError(
                [
                    {"loc": ("body", field), "type": code}
                    for field, code in error.fields.items()
                ]
            ) from None
        except ValueError:
            raise HTTPException(422) from None

    Principal = Annotated[Access, Depends(authentication.current_user)]
    Database = Annotated[Session, Depends(transaction, scope="function")]

    def notified(user_id: UUID, run_id: UUID) -> bool:
        with Session(engine) as db:
            return queries.notified(db, user_id, run_id)

    @app.websocket("/api/v1/updates")
    async def updates(
        ws: WebSocket, access: Annotated[Access, Depends(authentication.socket)]
    ) -> None:
        # shortcut: one database connection per open socket; share one listener
        # when open sockets approach the connection limit.
        async with notices.listening(engine) as stream:
            # Accept only once listening, so a refetch after connect misses nothing.
            await ws.accept()

            async def forward() -> None:
                async for notice in stream:
                    # Re-check on every notice: access may have changed since connect.
                    if await run_in_threadpool(notified, access.user_id, notice.run_id):
                        await ws.send_text(notice.model_dump_json())

            async def departure() -> None:
                # Client messages have no meaning here. Reading them is the only
                # way to learn that the client left or the server is stopping.
                while (await ws.receive())["type"] != "websocket.disconnect":
                    pass

            sending = asyncio.create_task(forward())
            leaving = asyncio.create_task(departure())
            try:
                await asyncio.wait(
                    (sending, leaving), return_when=asyncio.FIRST_COMPLETED
                )
            finally:
                # Also runs when the token expires, which cancels this handler.
                gone = leaving.done()
                sending.cancel()
                leaving.cancel()
                await asyncio.gather(sending, leaving, return_exceptions=True)
        if gone:
            return
        await sending
        # The listener lost its connection: the client reconnects and refetches.
        await ws.close(code=1012)

    @app.post("/api/v1/runs", responses=problems(401, 403, 404, 409, 422))
    def start(body: StartRun, key: Key, access: Principal, db: Database) -> RunView:
        return _command(db, access, key, body, clock(), retention)

    @app.get("/api/v1/runs", responses=problems(401, 422))
    def runs(
        access: Principal,
        db: Database,
        limit: Limit = 50,
        cursor: str | None = None,
        team: str | None = None,
        archived: bool = False,
        status: Annotated[list[RunStatus] | None, Query()] = None,
    ) -> RunPage:
        try:
            return queries.runs(
                db, access.user_id, limit, cursor, team, archived, status or ()
            )
        except ValueError:
            raise HTTPException(422) from None

    @app.get("/api/v1/runs/{id}", responses=problems(401, 403, 404, 422))
    def show_run(id: UUID, access: Principal, db: Database) -> RunView:
        return queries.run_detail(db, access.user_id, id)

    @app.post("/api/v1/runs/{id}/cancel", responses=problems(401, 403, 404, 409, 422))
    def cancel(
        id: UUID, body: CancelRun, key: Key, access: Principal, db: Database
    ) -> RunView:
        require_admin(db, access.user_id)
        at = clock()
        digest = sha256(
            json.dumps({"run": str(id), "reason": body.reason}, sort_keys=True).encode()
        ).digest()
        return _receipted(
            db,
            access,
            key,
            "cancel",
            digest,
            at,
            retention,
            lambda: execution.cancel(db, id, access, body.reason, at),
        )

    @app.post("/api/v1/runs/{id}/archive", responses=problems(401, 403, 404, 409, 422))
    def archive(id: UUID, key: Key, access: Principal, db: Database) -> RunView:
        require_admin(db, access.user_id)
        at = clock()
        digest = sha256(str(id).encode()).digest()
        return _receipted(
            db,
            access,
            key,
            "archive",
            digest,
            at,
            retention,
            lambda: execution.archive(db, id, access, at),
        )

    def visible_command(
        db: Session,
        access: Access,
        run_id: UUID,
        body: RevertRun | UndoRevert | CloseVote,
        key: UUID,
        operation: str,
        act: Callable[[datetime], Run],
    ) -> RunView:
        # A run the caller cannot see is not found, before any other refusal.
        queries.run_detail(db, access.user_id, run_id)
        at = clock()
        request = json.dumps({"run": str(run_id), **body.model_dump()}, sort_keys=True)
        digest = sha256(request.encode()).digest()
        return _receipted(
            db, access, key, operation, digest, at, retention, lambda: act(at)
        )

    @app.post("/api/v1/runs/{id}/revert", responses=problems(401, 403, 404, 409, 422))
    def revert(
        id: UUID, body: RevertRun, key: Key, access: Principal, db: Database
    ) -> RunView:
        return visible_command(
            db,
            access,
            id,
            body,
            key,
            "revert",
            lambda at: execution.revert(
                db, id, access, body.target_step, body.reason, body.head_seq, at
            ),
        )

    @app.post(
        "/api/v1/runs/{id}/revert/undo", responses=problems(401, 403, 404, 409, 422)
    )
    def undo_revert(
        id: UUID, body: UndoRevert, key: Key, access: Principal, db: Database
    ) -> RunView:
        return visible_command(
            db,
            access,
            id,
            body,
            key,
            "undo_revert",
            lambda at: execution.undo_revert(
                db, id, access, body.reason, body.head_seq, at
            ),
        )

    @app.get(
        "/api/v1/runs/{id}/deliverables", responses=problems(401, 403, 404, 422, 503)
    )
    def outputs(id: UUID, access: Principal, db: Database) -> Deliverables:
        return deliverables(db, data_engine, access.user_id, id)

    @app.get("/api/v1/runs/{id}/replay", responses=problems(401, 403, 404, 422))
    def replay_run(id: UUID, access: Principal, db: Database) -> ReplayReport:
        return queries.verify_run(db, access.user_id, id)

    @app.get("/api/v1/runs/{id}/activations", responses=problems(401, 403, 404, 422))
    def activations(id: UUID, access: Principal, db: Database) -> RunProgress:
        return queries.progress(db, access.user_id, id)

    @app.get("/api/v1/runs/{id}/tasks", responses=problems(401, 403, 404, 422))
    def run_tasks(
        id: UUID,
        access: Principal,
        db: Database,
        limit: Limit = 50,
        cursor: str | None = None,
    ) -> RunTaskList:
        try:
            return queries.run_tasks(db, access.user_id, id, limit, cursor)
        except ValueError:
            raise HTTPException(422) from None

    @app.post("/api/v1/runs/{id}/name", responses=problems(401, 403, 404, 409, 422))
    def rename(
        id: UUID, body: RenameRun, key: Key, access: Principal, db: Database
    ) -> RunView:
        at = clock()
        digest = sha256(
            json.dumps({"run": str(id), "name": body.name}, sort_keys=True).encode()
        ).digest()
        return _receipted(
            db,
            access,
            key,
            "rename",
            digest,
            at,
            retention,
            lambda: execution.rename(db, id, access, body.name, at),
        )

    @app.get("/api/v1/runs/{id}/events", responses=problems(401, 403, 404, 422))
    def events(
        id: UUID,
        access: Principal,
        db: Database,
        after_seq: Annotated[int, Query(ge=0)] = 0,
        limit: Limit = 50,
    ) -> EventPage:
        return queries.events(db, access.user_id, id, after_seq, limit)

    @app.get("/api/v1/activations", responses=problems(401, 422))
    def open_votes(
        access: Principal, db: Database, limit: Limit = 50, cursor: str | None = None
    ) -> OpenVotePage:
        try:
            return queries.open_votes(db, access.user_id, limit, cursor)
        except ValueError:
            raise HTTPException(422) from None

    @app.post(
        "/api/v1/activations/{id}/close",
        responses=problems(401, 403, 404, 409, 422),
    )
    def close_vote(
        id: UUID, body: CloseVote, key: Key, access: Principal, db: Database
    ) -> RunView:
        return visible_command(
            db,
            access,
            queries.run_of_vote(db, access.user_id, id),
            body,
            key,
            f"close:{id}",
            lambda at: execution.close(db, id, access, body.head_seq, at),
        )

    @app.get("/api/v1/tasks", responses=problems(401, 422))
    def tasks(
        access: Principal,
        db: Database,
        limit: Limit = 50,
        cursor: str | None = None,
        run: UUID | None = None,
    ) -> TaskPage:
        try:
            return queries.tasks(db, access.user_id, limit, cursor, run)
        except ValueError:
            raise HTTPException(422) from None

    @app.get("/api/v1/tasks/{id}", responses=problems(401, 403, 404, 422))
    def show_task(id: UUID, access: Principal, db: Database) -> TaskView:
        view = queries.task_detail(db, access.user_id, id)
        view.previous = previous_answers(db, data_engine, access.user_id, id)
        return view

    @app.post(
        "/api/v1/tasks/{id}/submissions", responses=problems(401, 403, 404, 409, 422)
    )
    def submit(
        id: UUID, body: Submission, key: Key, access: Principal, db: Database
    ) -> RunView:
        return _command(db, access, key, body, clock(), retention, id)
