"""Consume webhook delivery jobs until stopped (ADR-0020, ADR-0093)."""

import asyncio
import logging
from collections.abc import Callable
from datetime import timedelta
from uuid import UUID

import psycopg
from pgqueuer import Job, PsycopgDriver, Queries, QueueManager

from ..notifications.delivery import DeliveryFailed
from .jobs import DELIVERY, SETTINGS

logger = logging.getLogger(__name__)
_REASONS = {
    "transport": "the connection failed",
    "dns": "the host name did not resolve",
    "unsafe_target": "the host does not resolve only to public addresses",
    "secret": "a stored secret cannot be opened",
}


def _reason(error_class: str) -> str:
    """Return the operator-facing reason for a failed attempt."""
    if error_class.startswith("http_"):
        status = error_class.removeprefix("http_")
        if status in ("401", "403"):
            return f"the receiver rejected the credentials (HTTP {status})"
        return f"the receiver answered with HTTP {status}"
    return _REASONS[error_class]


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
            notification_id = UUID(message.payload.decode())
            try:
                await asyncio.to_thread(deliver, notification_id)
            except DeliveryFailed as failure:
                # deliver has recorded the failure and any retry, so log one line.
                logger.error(
                    "Webhook delivery %s failed: %s",
                    notification_id,
                    _reason(failure.error_class),
                )

        running = asyncio.create_task(manager.run(dequeue_timeout=timedelta(seconds=1)))
        logger.info("Webhook delivery consumer started.")
        await stop.wait()
        manager.shutdown.set()
        await running
        logger.info("Webhook delivery consumer stopped.")
