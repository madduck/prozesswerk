"""ADR-0020: PgQueuer must share SQLAlchemy’s physical transaction."""

import asyncio
from collections.abc import Iterator

import psycopg
import pytest
from pgqueuer import DBSettings, PsycopgDriver, Queries, SyncPsycopgDriver, SyncQueries
from sqlalchemy import Connection, Engine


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
    with postgres.connect() as writer, postgres.connect() as observer:
        transaction = writer.begin()
        writer.exec_driver_sql("INSERT INTO queue_probe.events VALUES (1)")
        driver = SyncPsycopgDriver(writer.connection.driver_connection)
        jobs = SyncQueries(driver, queue_schema).enqueue("probe", b"1")
        assert len(jobs) == 1
        assert _counts(writer) == (1, 1)
        assert _counts(observer) == (0, 0)
        observer.rollback()
        if commit:
            transaction.commit()
        else:
            transaction.rollback()
        assert _counts(observer) == ((1, 1) if commit else (0, 0))
