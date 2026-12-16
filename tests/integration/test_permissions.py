"""T-27: PostgreSQL must enforce append-only access for the runtime login."""

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine
from sqlalchemy.exc import ProgrammingError


@pytest.mark.story("US-AUD-04")
def test_t27_application_cannot_rewrite_history(app_database: Engine) -> None:
    with app_database.begin() as conn:
        assert conn.exec_driver_sql("SELECT current_user").scalar_one() == "runtime"
        assert (
            conn.exec_driver_sql(
                "SELECT pg_has_role(current_user, 'prozesswerk_owner', 'MEMBER')"
            ).scalar_one()
            is False
        )
        assert conn.exec_driver_sql(
            "SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname = 'public'"
        ).scalars().all() == ["prozesswerk_owner"]
        conn.exec_driver_sql("""INSERT INTO system_event (id, type, actor, occurred_at, payload, schema_version)
            VALUES ('00000000-0000-0000-0000-000000000001', 'AdminBootstrapped', 'runtime', '2026-01-01T00:00:00Z', '{}', 1)""")
        for statement in [
            "UPDATE system_event SET actor = 'other'",
            "DELETE FROM system_event",
            "TRUNCATE system_event",
            "DROP TABLE system_event",
            "UPDATE event SET payload = '{}'",
            "DELETE FROM event",
            "TRUNCATE event",
            "DROP TABLE event",
            "SELECT body FROM data_record",
            "UPDATE data_record SET body = '{}'",
            "DELETE FROM data_record",
            "TRUNCATE data_record",
            "SET ROLE prozesswerk_data",
            "DELETE FROM alembic_version",
            "SET ROLE prozesswerk_owner",
        ]:
            with pytest.raises(ProgrammingError) as error, conn.begin_nested():
                conn.exec_driver_sql(statement)
            assert error.value.orig.sqlstate == "42501"
        assert (
            conn.exec_driver_sql("SELECT actor FROM system_event").scalar_one()
            == "runtime"
        )


def test_upgrade_preserves_groups_and_downgrade_removes_grants(
    connection: Connection,
) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0002")
    connection.exec_driver_sql(
        """INSERT INTO "group" (id, name) VALUES ('00000000-0000-0000-0000-000000000002', 'Finance')"""
    )
    command.upgrade(config, "0003")
    assert connection.exec_driver_sql(
        'SELECT name FROM "group" ORDER BY name'
    ).scalars().all() == ["Administrators", "Finance"]
    privilege = """SELECT has_table_privilege('prozesswerk_app', '"group"', 'SELECT')"""
    assert connection.exec_driver_sql(privilege).scalar_one() is True
    command.downgrade(config, "0002")
    assert connection.exec_driver_sql(privilege).scalar_one() is False
