"""Watch the due dates of open steps, and escalate those that have passed (ADR-0131)."""

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from sqlalchemy import Engine, text
from sqlmodel import Session, col, select

from ..db.runs import Activation, Run
from .execution import escalate

logger = logging.getLogger(__name__)

# One slow statement must hold up neither the other steps nor a shutdown.
_PATIENCE = text("SET LOCAL statement_timeout = '10s'")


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


def sweep(
    engine: Engine,
    at: datetime,
    *,
    stuck: set[UUID] | None = None,
    stopping: Callable[[], bool] = lambda: False,
) -> None:
    """Escalate every step that is due, each in a transaction of its own.

    A step that cannot escalate, for example because nobody could do what follows,
    stays as it is and is tried again next time. `stuck` remembers these, so that
    each is logged once.
    """
    stuck = set() if stuck is None else stuck
    with Session(engine) as db:
        due = overdue(db, at)
    stuck.intersection_update(due)
    for step in due:
        if stopping():
            return
        try:
            with Session(engine) as db, db.begin():
                db.execute(_PATIENCE)
                fired = escalate(db, step, at)
        except Exception:  # One run must not stop the others.
            if step not in stuck:
                logger.exception("Cannot escalate activation %s.", step)
            stuck.add(step)
        else:
            if fired:
                logger.info("Escalated activation %s.", step)


async def watch(
    engine: Engine,
    clock: Callable[[], datetime],
    stop: asyncio.Event,
    every: float = 5.0,
) -> None:
    """Sweep every few seconds until `stop` is set.

    The due dates are in the database, so nothing is lost while no server runs.
    """
    stuck: set[UUID] = set()
    away = False
    logger.info("Watching for overdue steps every %s seconds.", every)
    while not stop.is_set():
        try:
            await asyncio.to_thread(
                sweep, engine, clock(), stuck=stuck, stopping=stop.is_set
            )
            away = False
        except Exception:  # The database may be away for a while.
            if not away:
                logger.exception("Cannot look for overdue steps.")
            away = True
        try:
            await asyncio.wait_for(stop.wait(), every)
        except TimeoutError:
            continue
