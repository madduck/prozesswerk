"""Integration tests use the real migration chain."""

from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection
from sqlmodel import Session


@pytest.fixture
def session(connection: Connection) -> Iterator[Session]:
    """Give each test a migrated database within its rollback boundary."""
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "head")
    with Session(connection, join_transaction_mode="create_savepoint") as session:
        yield session
