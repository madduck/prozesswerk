from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection, inspect
from sqlmodel import SQLModel


def test_baseline(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0001")
    assert MigrationContext.configure(connection).get_current_revision() == "0001"
    command.downgrade(config, "base")
    assert MigrationContext.configure(connection).get_current_revision() is None


def test_identity_upgrade_and_downgrade(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0001")
    command.upgrade(config, "0002")
    assert "identity" in inspect(connection).get_table_names()
    command.downgrade(config, "0001")
    assert inspect(connection).get_table_names() == ["alembic_version"]


def test_head_matches_models(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "head")
    assert (
        compare_metadata(MigrationContext.configure(connection), SQLModel.metadata)
        == []
    )
