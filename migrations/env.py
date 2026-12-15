"""Migrate the database selected by the caller."""

from alembic import context

from prozesswerk.db.identity import User

if context.is_offline_mode():
    context.configure(
        dialect_name="postgresql", literal_binds=True, target_metadata=User.metadata
    )
else:
    context.configure(
        connection=context.config.attributes["connection"],
        target_metadata=User.metadata,
    )

with context.begin_transaction():
    context.run_migrations()
