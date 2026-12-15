"""Retention policy for completed requests."""

from datetime import timedelta

from pydantic import BaseModel, Field


class CleanupConfig(BaseModel):
    """Keep idempotency receipts for one day unless configured otherwise."""

    idempotency_retention: timedelta = Field(default=timedelta(days=1), gt=timedelta(0))
