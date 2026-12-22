"""Queue PgQueuer jobs in the caller’s transaction (ADR-0020, ADR-0093)."""

from uuid import UUID

from pgqueuer import DBSettings, SyncQueries
from sqlmodel import Session

from .driver import SessionDriver

SETTINGS = DBSettings()
DELIVERY = "webhook_delivery"


def enqueue_delivery(db: Session, notification_id: UUID) -> None:
    """Queue delivery of one outbox row, in the same transaction as its event."""
    SyncQueries(SessionDriver(db), SETTINGS).enqueue(
        DELIVERY, str(notification_id).encode()
    )
