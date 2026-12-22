"""Consume webhook delivery jobs until stopped (ADR-0020, ADR-0093)."""

import asyncio
from collections.abc import Callable
from datetime import timedelta
from uuid import UUID

import psycopg
from pgqueuer import Job, PsycopgDriver, Queries, QueueManager

from .jobs import DELIVERY, SETTINGS


async def serve(url: str, deliver: Callable[[UUID], None], stop: asyncio.Event) -> None:
    """Run delivery jobs one at a time, in queue order, until `stop` is set.

    One job at a time keeps the events of a run in sequence order (ADR-0093).
    """
    async with await psycopg.AsyncConnection.connect(
        url, autocommit=True
    ) as connection:
        manager = QueueManager(
            Queries(PsycopgDriver(connection), SETTINGS), channel=SETTINGS.channel
        )

        @manager.entrypoint(DELIVERY, concurrency_limit=1)
        async def job(message: Job) -> None:
            # Every delivery job carries the outbox row id (ADR-0093).
            assert message.payload is not None
            await asyncio.to_thread(deliver, UUID(message.payload.decode()))

        running = asyncio.create_task(manager.run(dequeue_timeout=timedelta(seconds=1)))
        await stop.wait()
        manager.shutdown.set()
        await running
