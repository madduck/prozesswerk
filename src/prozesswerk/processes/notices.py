"""Announce run changes through PostgreSQL ``NOTIFY`` (ADR-0072).

PostgreSQL delivers a notification only when its transaction commits, so a
listener never hears of a change that was rolled back.
"""

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing, asynccontextmanager

import psycopg
from sqlalchemy import Engine, func
from sqlmodel import Session, select

from ..schemas import RunNotice

CHANNEL = "pw_run"


def notify(db: Session, notice: RunNotice) -> None:
    """Queue a notice that PostgreSQL sends when the transaction commits."""
    # No autoflush: callers record events while their rows are half-updated.
    with db.no_autoflush:
        db.exec(select(func.pg_notify(CHANNEL, notice.model_dump_json())))


@asynccontextmanager
async def listening(engine: Engine) -> AsyncIterator[AsyncIterator[RunNotice]]:
    """Listen on a dedicated connection; the stream ends if the connection fails."""
    url = engine.url.set(drivername="postgresql")
    async with await psycopg.AsyncConnection.connect(
        url.render_as_string(hide_password=False), autocommit=True
    ) as connection:
        await connection.execute(f"LISTEN {CHANNEL}")
        # A stream that stops halfway through a notice still locks the connection,
        # which then waits for ever to close.
        async with aclosing(_stream(connection)) as stream:
            yield stream


async def _stream(connection: psycopg.AsyncConnection) -> AsyncGenerator[RunNotice]:
    try:
        async with aclosing(connection.notifies()) as messages:
            async for message in messages:
                yield RunNotice.model_validate_json(message.payload)
    except psycopg.OperationalError:
        return
