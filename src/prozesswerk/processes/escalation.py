"""Watch the due dates of open steps, and escalate those that have passed (ADR-0131)."""

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.runs import Activation, Run
from .execution import escalate

logger = logging.getLogger(__name__)


def overdue(db: Session, at: datetime) -> list[UUID]:
    """Return the open steps to which a strategy applies now, longest overdue first."""
    return list(
        db.exec(
            select(Activation.id)
            .join(Run)
            .where(
                Run.status == "running",
                Activation.status == "open",
                col(Activation.reverted_seq).is_(None),
                col(Activation.escalation).is_not(None),
                col(Activation.deadline_at) <= at,
            )
            .order_by(col(Activation.deadline_at), col(Activation.id))
        )
    )


def sweep(engine: Engine, at: datetime) -> None:
    """Escalate every step that is due, each in a transaction of its own.

    A step that cannot escalate, for example because nobody could do what follows,
    stays as it is. It is logged and tried again next time.
    """
    with Session(engine) as db:
        due = overdue(db, at)
    for step in due:
        try:
            with Session(engine) as db, db.begin():
                escalate(db, step, at)
        except Exception:  # One run must not stop the others.
            logger.exception("Cannot escalate activation %s.", step)


async def watch(
    engine: Engine,
    clock: Callable[[], datetime],
    stop: asyncio.Event,
    every: float = 5.0,
) -> None:
    """Sweep every few seconds until `stop` is set.

    The due dates are in the database, so nothing is lost while no server runs.
    """
    while not stop.is_set():
        try:
            await asyncio.to_thread(sweep, engine, clock())
        except Exception:  # The database may be away for a while.
            logger.exception("Cannot look for overdue steps.")
        try:
            await asyncio.wait_for(stop.wait(), every)
        except TimeoutError:
            continue
