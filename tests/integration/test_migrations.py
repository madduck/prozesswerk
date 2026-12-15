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


def test_sessions_preserve_existing_audit_events(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0003")
    connection.exec_driver_sql("""INSERT INTO system_event (id, type, actor, occurred_at, payload, schema_version)
        VALUES ('00000000-0000-0000-0000-000000000001', 'AdminBootstrapped', 'runtime', '2026-01-01T00:00:00Z', '{}', 1)""")
    command.upgrade(config, "0004")
    assert "spent_refresh" in inspect(connection).get_table_names()
    command.downgrade(config, "0003")
    assert (
        connection.exec_driver_sql("SELECT type FROM system_event").scalar_one()
        == "AdminBootstrapped"
    )


def test_login_counters_preserve_identities(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0004")
    command.upgrade(config, "0005")
    assert "login_failures" in inspect(connection).get_table_names()
    command.downgrade(config, "0004")
    assert (
        connection.exec_driver_sql('SELECT name FROM "group"').scalar_one()
        == "Administrators"
    )


def test_revocation_receipts_preserve_login_counters(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0005")
    connection.exec_driver_sql(
        "INSERT INTO login_failures VALUES ('test', 2, '2026-01-01T00:00:00Z')"
    )
    command.upgrade(config, "0006")
    assert "revocation_receipt" in inspect(connection).get_table_names()
    command.downgrade(config, "0005")
    assert (
        connection.exec_driver_sql("SELECT failures FROM login_failures").scalar_one()
        == 2
    )


def test_head_matches_models(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "head")
    assert (
        compare_metadata(MigrationContext.configure(connection), SQLModel.metadata)
        == []
    )
