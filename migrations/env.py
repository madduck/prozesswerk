"""Migrate the database selected by the caller."""

from alembic import context
from sqlmodel import SQLModel

if context.is_offline_mode():
    context.configure(
        dialect_name="postgresql", literal_binds=True, target_metadata=SQLModel.metadata
    )
else:
    context.configure(
        connection=context.config.attributes["connection"],
        target_metadata=SQLModel.metadata,
    )

with context.begin_transaction():
    context.run_migrations()
