"""Queue PgQueuer jobs in the caller’s transaction (ADR-0020, ADR-0093)."""

from datetime import timedelta
from uuid import UUID

from pgqueuer import DBSettings, SyncQueries
from sqlmodel import Session

from .driver import SessionDriver

SETTINGS = DBSettings()
DELIVERY = "webhook_delivery"


def enqueue_delivery(
    db: Session, notification_id: UUID, wait: timedelta | None = None
) -> None:
    """Queue delivery of one outbox row, after `wait`, in the caller’s transaction.

    PgQueuer counts `wait` from the database clock (`NOW()`), so it is not the
    injected clock (ADR-0094).
    """
    SyncQueries(SessionDriver(db), SETTINGS).enqueue(
        DELIVERY, str(notification_id).encode(), execute_after=wait
    )
