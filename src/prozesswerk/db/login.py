"""Persistent failure counters shared across login workers."""

from datetime import datetime

import sqlalchemy as sa
from sqlmodel import Field, SQLModel


class LoginFailures(SQLModel, table=True):
    """One fixed window per hashed username or client address."""

    __tablename__ = "login_failures"
    key: bytes = Field(primary_key=True)
    failures: int
    expires_at: datetime = Field(sa_type=sa.DateTime(timezone=True), index=True)
