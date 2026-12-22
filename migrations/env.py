"""Run migrations as the non-login owner, never as the runtime role."""

from contextlib import ExitStack

from alembic import context
from sqlmodel import SQLModel

from prozesswerk.db import (  # noqa: F401 — register model metadata
    audit,
    definitions,
    identity,
    login,
    notifications,
    runs,
    sessions,
)
from prozesswerk.db.engine import database_engine

with ExitStack() as stack:
    if context.is_offline_mode():
        context.configure(
            dialect_name="postgresql",
            literal_binds=True,
            target_metadata=SQLModel.metadata,
        )
    else:
        connection = context.config.attributes.get("connection")
        if connection is None:
            engine = database_engine()
            stack.callback(engine.dispose)
            connection = stack.enter_context(engine.begin())
        context.configure(connection=connection, target_metadata=SQLModel.metadata)

    with context.begin_transaction():
        context.execute("SET LOCAL ROLE prozesswerk_owner")
        context.run_migrations()
