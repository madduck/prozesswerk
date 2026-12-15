"""ADR-0020: PgQueuer must share SQLAlchemy’s physical transaction."""

import asyncio
from collections.abc import Iterator
from datetime import timedelta
from multiprocessing import get_context
from multiprocessing.connection import Connection as Pipe
from typing import ClassVar
from uuid import UUID

import psycopg
import pytest
from pgqueuer import DBSettings, Job, PsycopgDriver, Queries, QueueManager, SyncQueries
from sqlalchemy import Connection, Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlmodel import Session

from prozesswerk.queue.driver import SessionDriver


class ProbeBase(DeclarativeBase):
    pass


class Event(ProbeBase):
    __tablename__ = "events"
    __table_args__: ClassVar = {"schema": "queue_probe"}
    id: Mapped[int] = mapped_column(primary_key=True)


@pytest.fixture
def queue_schema(postgres: Engine) -> Iterator[DBSettings]:
    """Isolate the queue because these tests must commit real transactions."""
    settings = DBSettings(db_schema="queue_probe")

    async def install() -> None:
        url = postgres.url.set(drivername="postgresql").render_as_string(
            hide_password=False
        )
        async with await psycopg.AsyncConnection.connect(url, autocommit=True) as conn:
            await Queries(PsycopgDriver(conn), settings).install()

    try:
        asyncio.run(install())
        with postgres.begin() as conn:
            conn.exec_driver_sql(
                "CREATE TABLE queue_probe.events (id integer PRIMARY KEY)"
            )
        yield settings
    finally:
        with postgres.begin() as conn:
            conn.exec_driver_sql("DROP SCHEMA IF EXISTS queue_probe CASCADE")


def _worker(url: str, settings: DBSettings, started: Pipe | None) -> tuple[int, UUID]:
    async def serve() -> tuple[int, UUID]:
        async with await psycopg.AsyncConnection.connect(url, autocommit=True) as conn:
            queries = Queries(PsycopgDriver(conn), settings)
            manager = QueueManager(queries, channel=settings.channel)
            received = []

            @manager.entrypoint("recover")
            async def recover(job: Job) -> None:
                received.append(job)
                if started is not None:
                    started.send((job.id, job.payload, job.queue_manager_id))
                    await asyncio.Event().wait()
                manager.shutdown.set()

            async with asyncio.timeout(12):
                await manager.run(
                    batch_size=1,
                    dequeue_timeout=timedelta(milliseconds=100),
                    heartbeat_timeout=timedelta(seconds=1),
                )
            assert len(received) == 1
            job = received[0]
            job_id = job.id
            assert job.payload == b"original"
            assert job.queue_manager_id is not None
            assert await queries.queue_job_by_id(job_id) is None
            assert await queries.job_status([job_id]) == [(job_id, "successful")]
            return job_id, job.queue_manager_id

    return asyncio.run(serve())


def test_replacement_claims_job_after_worker_dies(
    postgres: Engine, queue_schema: DBSettings
) -> None:
    with Session(postgres) as writer, writer.begin():
        (job_id,) = SyncQueries(SessionDriver(writer), queue_schema).enqueue(
            "recover", b"original"
        )
    url = postgres.url.set(drivername="postgresql").render_as_string(
        hide_password=False
    )
    context = get_context("spawn")
    reader, sender = context.Pipe(duplex=False)
    with reader, sender:
        child = context.Process(target=_worker, args=(url, queue_schema, sender))
        child.start()
        sender.close()
        try:
            assert reader.poll(15)
            picked, payload, owner = reader.recv()
            assert (picked, payload) == (job_id, b"original")
            assert owner is not None
        finally:
            child.kill()
            child.join(timeout=5)
        assert not child.is_alive()
    recovered, new_owner = _worker(url, queue_schema, None)
    assert recovered == job_id
    assert new_owner != owner


def _counts(conn: Connection) -> tuple[int, int]:
    events, jobs = conn.exec_driver_sql("""
        SELECT (SELECT count(*) FROM queue_probe.events),
               (SELECT count(*) FROM queue_probe.pgqueuer)
    """).one()
    return events, jobs


@pytest.mark.parametrize("commit", [False, True], ids=["rollback", "commit"])
def test_event_and_job_are_atomic(
    postgres: Engine, queue_schema: DBSettings, commit: bool
) -> None:
    with Session(postgres) as writer, postgres.connect() as observer:
        transaction = writer.begin()
        writer.add(Event(id=1))
        writer.flush()
        jobs = SyncQueries(SessionDriver(writer), queue_schema).enqueue("probe", b"1")
        assert len(jobs) == 1
        assert _counts(writer.connection()) == (1, 1)
        assert _counts(observer) == (0, 0)
        observer.rollback()
        if commit:
            transaction.commit()
        else:
            transaction.rollback()
        assert _counts(observer) == ((1, 1) if commit else (0, 0))


def test_failed_flush_rolls_back_enqueue(
    postgres: Engine, queue_schema: DBSettings
) -> None:
    with Session(postgres) as writer, postgres.connect() as observer:
        with pytest.raises(IntegrityError), writer.begin():
            queue = SyncQueries(SessionDriver(writer), queue_schema)
            assert len(queue.enqueue("probe", b"1")) == 1
            writer.add_all([Event(id=1), Event(id=1)])
            writer.flush()
        assert _counts(observer) == (0, 0)
