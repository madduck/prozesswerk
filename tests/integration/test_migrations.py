import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection, inspect
from sqlalchemy.exc import IntegrityError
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


def test_downgrade_cannot_erase_revocation_history(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0004")
    connection.exec_driver_sql("""INSERT INTO system_event (id,type,actor,occurred_at,payload,schema_version)
        VALUES ('00000000-0000-0000-0000-000000000001','SessionRevoked','runtime','2026-01-01T00:00:00Z','{}',1)""")
    with pytest.raises(IntegrityError) as error, connection.begin_nested():
        command.downgrade(config, "0003")
    assert error.value.orig.diag.constraint_name == "system_event_type"
    assert MigrationContext.configure(connection).get_current_revision() == "0004"
    assert (
        connection.exec_driver_sql("SELECT type FROM system_event").scalar_one()
        == "SessionRevoked"
    )


def test_downgrade_cannot_erase_reactivation_history(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0023")
    connection.exec_driver_sql("""INSERT INTO system_event (id,type,actor,occurred_at,payload,schema_version)
        VALUES ('00000000-0000-0000-0000-000000000001','UserReactivated','runtime','2026-01-01T00:00:00Z','{}',1)""")
    with pytest.raises(IntegrityError) as error, connection.begin_nested():
        command.downgrade(config, "0022")
    assert error.value.orig.diag.constraint_name == "system_event_type"
    assert MigrationContext.configure(connection).get_current_revision() == "0023"


def test_downgrade_cannot_erase_display_name_history(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0024")
    connection.exec_driver_sql("""INSERT INTO system_event (id,type,actor,occurred_at,payload,schema_version)
        VALUES ('00000000-0000-0000-0000-000000000001','DisplayNameChanged','runtime','2026-01-01T00:00:00Z','{}',1)""")
    with pytest.raises(IntegrityError) as error, connection.begin_nested():
        command.downgrade(config, "0023")
    assert error.value.orig.diag.constraint_name == "system_event_type"
    assert MigrationContext.configure(connection).get_current_revision() == "0024"


def test_federation_round_trip_preserves_local_state(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0006")
    connection.exec_driver_sql("""INSERT INTO "user" (id,display_name,is_active) VALUES
      ('00000000-0000-0000-0000-000000000001','Jane',true)""")
    connection.exec_driver_sql("""INSERT INTO session (id,user_id,provider,refresh_hash,expires_at) VALUES
      ('00000000-0000-0000-0000-000000000002','00000000-0000-0000-0000-000000000001','local','digest','2027-01-01T00:00:00Z')""")
    connection.exec_driver_sql("""INSERT INTO system_event (id,type,actor,occurred_at,payload,schema_version)
        VALUES ('00000000-0000-0000-0000-000000000003','AdminBootstrapped','runtime','2026-01-01T00:00:00Z','{}',1)""")
    for previous, current, table in [
        ("0006", "0007", "provider_credential"),
        ("0007", "0008", "login_attempt"),
        ("0008", "0009", "device_grant"),
    ]:
        command.upgrade(config, current)
        assert inspect(connection).has_table(table)
        command.downgrade(config, previous)
        assert not inspect(connection).has_table(table)
        command.upgrade(config, current)
    command.upgrade(config, "0010")
    assert "ix_system_event_page" in {
        i["name"] for i in inspect(connection).get_indexes("system_event")
    }
    command.downgrade(config, "0009")
    assert "ix_system_event_page" not in {
        i["name"] for i in inspect(connection).get_indexes("system_event")
    }
    command.upgrade(config, "head")
    command.downgrade(config, "0006")
    assert (
        connection.exec_driver_sql("SELECT refresh_hash FROM session").scalar_one()
        == b"digest"
    )
    assert (
        connection.exec_driver_sql("SELECT type FROM system_event").scalar_one()
        == "AdminBootstrapped"
    )


def _ours(object_: object, name: str | None, type_: str, *_: object) -> bool:
    """Leave PgQueuer’s tables to the library, which owns their design (ADR-0020)."""
    return type_ != "table" or not (name or "").startswith("pgqueuer")


def test_head_matches_models(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "head")
    context = MigrationContext.configure(connection, opts={"include_object": _ours})
    assert compare_metadata(context, SQLModel.metadata) == []


def test_activation_deadline_is_nullable_and_removable(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0030")
    command.upgrade(config, "0031")
    columns = {
        column["name"]: column
        for column in inspect(connection).get_columns("activation")
    }
    assert columns["deadline_at"]["nullable"] is True
    command.downgrade(config, "0030")
    assert "deadline_at" not in {
        column["name"] for column in inspect(connection).get_columns("activation")
    }
