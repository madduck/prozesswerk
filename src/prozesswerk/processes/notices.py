"""Announce run changes through PostgreSQL ``NOTIFY`` (ADR-0072).

PostgreSQL delivers a notification only when its transaction commits, so a
listener never hears of a change that was rolled back.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import psycopg
from sqlalchemy import Engine, func
from sqlmodel import Session, select

from ..api.schemas import RunNotice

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
        yield _stream(connection)


async def _stream(connection: psycopg.AsyncConnection) -> AsyncIterator[RunNotice]:
    try:
        async for message in connection.notifies():
            yield RunNotice.model_validate_json(message.payload)
    except psycopg.OperationalError:
        return
