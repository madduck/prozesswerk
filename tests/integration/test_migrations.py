import re
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from uuid import uuid4

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection, event, inspect
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlmodel import Session, SQLModel

from prozesswerk.db.definitions import (
    ArchivedProcess,
    Definition,
    DefinitionAsset,
    DefinitionDeclaredWebhook,
    DefinitionParticipant,
    DeploymentReceipt,
)
from prozesswerk.db.identity import Group, User, UserPreferences
from prozesswerk.db.login import DeviceGrant, LoginAttempt, LoginFailures
from prozesswerk.db.notifications import Notification, Webhook
from prozesswerk.db.runs import (
    Activation,
    CommandReceipt,
    DataRecord,
    Event,
    Run,
    Task,
)
from prozesswerk.db.sessions import (
    LoginSession,
    ProviderCredential,
    RevocationReceipt,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)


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


def _user(session: Session) -> User:
    user = User(display_name="Jane")
    session.add(user)
    session.flush()
    return user


def _group(session: Session) -> Group:
    group = Group(name="Auditors")
    session.add(group)
    session.flush()
    return group


def _audit_event(session: Session, event_type: str = "AdminBootstrapped") -> None:
    session.connection().exec_driver_sql(
        """INSERT INTO system_event (id,type,actor,occurred_at,payload,schema_version)
        VALUES ('00000000-0000-0000-0000-000000000001', %s, 'runtime', '2026-01-01T00:00:00Z', '{}', 1)""",
        (event_type,),
    )


def _login_session(session: Session) -> LoginSession:
    row = LoginSession(
        user_id=_user(session).id,
        provider="local",
        refresh_hash=b"digest",
        expires_at=NOW,
    )
    session.add(row)
    session.flush()
    return row


def _provider_credential(session: Session) -> None:
    row = _login_session(session)
    session.add(ProviderCredential(session_id=row.id, key_id="k1", ciphertext=b"x"))
    session.flush()


def _definition(session: Session) -> Definition:
    user = _user(session)
    row = Definition(
        name="checklist",
        version=1,
        bundle_hash="a" * 64,
        deployed_by=user.id,
        deployed_at=NOW,
    )
    session.add(row)
    session.flush()
    return row


def _people_list(session: Session) -> None:
    definition = _definition(session)
    session.add(
        DefinitionParticipant(definition_id=definition.id, name="party", kind="people")
    )
    session.flush()


def _archived_process(session: Session) -> None:
    session.add(ArchivedProcess(name="Draft"))
    session.flush()


def _timer_that_ends_its_step(session: Session) -> None:
    timer = b'<boundaryEvent id="late" attachedToRef="write">'
    session.add(
        DefinitionAsset(
            definition_id=_definition(session).id,
            path="process.bpmn",
            sha256="a" * 64,
            content=timer,
        )
    )
    session.flush()


def _user_locale(session: Session) -> None:
    session.add(User(display_name="Jane", locale="de"))
    session.flush()


def _user_preferences(session: Session) -> None:
    user = User(display_name="Jane")
    session.add(user)
    session.flush()
    session.add(UserPreferences(user_id=user.id, client="werkbank", data={"a": 1}))
    session.flush()


def _restored_definition(session: Session) -> None:
    first = _definition(session)
    session.add(Definition(**first.model_dump(exclude={"id", "version"}), version=2))
    session.flush()


def _step_filter(session: Session) -> None:
    session.add(
        DefinitionDeclaredWebhook(
            definition_id=_definition(session).id,
            name="finance",
            event_types=["StepCompleted::write"],
        )
    )
    session.flush()


def _run(
    session: Session,
    status: str = "running",
    name: str | None = None,
    completed_at: datetime | None = None,
) -> Run:
    definition = _definition(session)
    row = Run(
        definition_id=definition.id,
        starter_id=definition.deployed_by,
        name=name,
        status=status,
        head_seq=1,
        started_at=NOW,
        completed_at=completed_at,
    )
    session.add(row)
    session.flush()
    return row


def _run_event(session: Session, event_type: str = "RunStarted") -> Run:
    row = _run(session)
    session.add(
        Event(
            run_id=row.id,
            seq=1,
            type=event_type,
            payload={"schema_version": 1},
            definition_id=row.definition_id,
            recorded_at=NOW,
        )
    )
    session.flush()
    return row


def _kickoff_record(session: Session) -> None:
    run = _run(session)
    session.add(
        DataRecord(
            run_id=run.id,
            kind="kickoff",
            body={},
            schema_version=1,
            created_seq=1,
            created_at=NOW,
        )
    )
    session.flush()


def _activation(session: Session, **fields: object) -> Activation:
    run = _run(session)
    values: dict[str, object] = {
        "run_id": run.id,
        "step_id": "prepare",
        "caused_by_seq": 1,
        "status": "open",
        "participant": "author",
        "completion_expr": "one",
        "completion_result": 1,
        "activated_at": NOW,
    }
    row = Activation(**(values | fields))
    session.add(row)
    session.flush()
    return row


def _proxy_task(session: Session, choice: str = "count") -> None:
    activation = _activation(session)
    actor = _user(session)
    proxy = _user(session)
    session.add(
        Task(
            activation_id=activation.id,
            actor_id=actor.id,
            status="submitted",
            choice=choice,
            source="proxy",
            submitted_by_id=proxy.id,
            reason="Away",
            submitted_seq=2,
            created_seq=1,
        )
    )
    session.flush()


def _webhook(session: Session) -> None:
    session.add(
        Webhook(
            name="ping",
            description="",
            url="https://example.org/hook",
            updated_at=NOW,
        )
    )
    session.flush()


def _notification(session: Session) -> None:
    run = _run_event(session)
    session.add(
        Notification(
            channel="webhook",
            run_id=run.id,
            event_seq=1,
            process_name="checklist",
            webhook_name="ping",
            status="pending",
            attempts=0,
            created_at=NOW,
        )
    )
    session.flush()


def _login_failures(session: Session) -> None:
    session.add(LoginFailures(key=b"k", failures=1, expires_at=NOW))
    session.flush()


def _revocation_receipt(session: Session) -> None:
    session.add(
        RevocationReceipt(
            actor_id=_user(session).id,
            key="k",
            request_hash=b"h",
            revoked=1,
            expires_at=NOW,
        )
    )
    session.flush()


def _login_attempt(session: Session) -> None:
    session.add(
        LoginAttempt(
            digest=b"d",
            nonce="n",
            return_to="/",
            redirect_uri="https://example.org/api/v1/auth/callback",
            expires_at=NOW,
        )
    )
    session.flush()


def _device_grant(session: Session) -> None:
    session.add(
        DeviceGrant(
            digest=b"d",
            ciphertext=b"c",
            key_id="k1",
            interval=5,
            next_poll=NOW,
            expires_at=NOW,
        )
    )
    session.flush()


def _deployment_receipt(session: Session) -> None:
    definition = _definition(session)
    session.add(
        DeploymentReceipt(
            actor_id=definition.deployed_by,
            key=uuid4(),
            definition_id=definition.id,
            expires_at=NOW,
        )
    )
    session.flush()


def _command_receipt(session: Session) -> None:
    session.add(
        CommandReceipt(
            actor_id=_user(session).id,
            operation="start",
            key=uuid4(),
            fingerprint=b"f",
            result={},
            expires_at=NOW,
        )
    )
    session.flush()


def _downgrade(session: Session, target: str) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = session.connection()
    command.downgrade(config, target)


def _revision(connection: Connection) -> str | None:
    return MigrationContext.configure(connection).get_current_revision()


def _schema(connection: Connection) -> object:
    """Snapshot tables, columns, checks and indexes, to prove a refusal changed nothing."""
    inspector = inspect(connection)
    return {
        table: (
            [
                (column["name"], str(column["type"]))
                for column in inspector.get_columns(table)
            ],
            sorted(inspector.get_check_constraints(table), key=lambda c: c["name"]),
            sorted(inspector.get_indexes(table), key=lambda i: i["name"]),
        )
        for table in inspector.get_table_names()
    }


# Target revision, seed for stored data, and the message the guard raises.
_GUARDS = [
    pytest.param(
        "0001", _user, "Cannot drop stored users or groups", id="0002-identities"
    ),
    pytest.param(
        "0001", _group, "Cannot drop stored users or groups", id="0002-groups"
    ),
    pytest.param(
        "0002", _audit_event, "Cannot drop stored system events", id="0003-audit-log"
    ),
    pytest.param(
        "0003", _login_session, "Cannot drop stored sessions", id="0004-sessions"
    ),
    pytest.param(
        "0006",
        _provider_credential,
        "Cannot drop stored provider credentials",
        id="0007-credentials",
    ),
    pytest.param(
        "0011", _definition, "Cannot drop stored definitions", id="0012-definitions"
    ),
    pytest.param("0013", _run, "Cannot drop stored runs", id="0014-runs"),
    pytest.param(
        "0018", _kickoff_record, "Cannot drop stored kickoff data", id="0019-kickoff"
    ),
    pytest.param(
        "0020",
        _proxy_task,
        "Cannot drop stored proxy submissions",
        id="0021-proxy-submissions",
    ),
    pytest.param(
        "0021",
        partial(_audit_event, event_type="GroupDeleted"),
        "Cannot drop group deletion events",
        id="0022-group-deletion",
    ),
    pytest.param(
        "0024",
        partial(_run, status="cancelled"),
        "Cannot drop cancelled runs",
        id="0025-cancelled-runs",
    ),
    pytest.param(
        "0024",
        partial(_run_event, event_type="RunCancelled"),
        "Cannot drop cancelled runs",
        id="0025-cancelled-events",
    ),
    pytest.param(
        "0025",
        partial(_run, status="archived"),
        "Cannot drop archived runs",
        id="0026-archived-runs",
    ),
    pytest.param(
        "0025",
        partial(_run_event, event_type="RunArchived"),
        "Cannot drop archived runs",
        id="0026-archived-events",
    ),
    pytest.param(
        "0028",
        partial(
            _activation,
            status="closed",
            closed_at=NOW,
            close_reason="quorum",
            outcome="ok",
        ),
        "Cannot drop voting closures",
        id="0029-voting-closures",
    ),
    pytest.param("0036", _webhook, "Cannot drop webhooks", id="0037-webhooks"),
    pytest.param(
        "0037",
        lambda db: _activation(db, date_defaults={"day": "2026-01-01"}),
        "Cannot drop activation date defaults",
        id="0038-date-defaults",
    ),
    pytest.param(
        "0029",
        _notification,
        "Cannot drop notification history",
        id="0030-notifications",
    ),
    pytest.param(
        "0030",
        partial(_activation, deadline_at=NOW),
        "Cannot drop activation deadlines",
        id="0031-deadlines",
    ),
    pytest.param(
        "0031",
        partial(_run, name="Named"),
        "Cannot drop run names",
        id="0032-run-names",
    ),
    pytest.param(
        "0031",
        partial(_run_event, event_type="RunRenamed"),
        "Cannot drop run names",
        id="0032-rename-events",
    ),
    pytest.param(
        "0042",
        partial(_run_event, event_type="RunReverted"),
        "Cannot drop reverts",
        id="0043-reverts",
    ),
    pytest.param(
        "0043",
        partial(_proxy_task, choice="veto"),
        "Cannot drop blocks",
        id="0044-blocks",
    ),
    pytest.param(
        "0045",
        _archived_process,
        "Cannot drop archived processes",
        id="0046-archived-processes",
    ),
    pytest.param(
        "0046",
        partial(_proxy_task, choice="note"),
        "Cannot drop abstentions or closers",
        id="0047-abstentions",
    ),
    pytest.param(
        "0046",
        lambda db: _activation(db, closers=[_user(db).id]),
        "Cannot drop abstentions or closers",
        id="0047-closers",
    ),
    pytest.param(
        "0047",
        partial(_run_event, event_type="EscalationFired"),
        "Cannot drop escalations",
        id="0048-escalation-events",
    ),
    pytest.param(
        "0047",
        lambda db: _activation(db, deadline_at=NOW, escalation=0),
        "Cannot drop escalations",
        id="0048-waiting-strategies",
    ),
    pytest.param(
        "0047",
        _timer_that_ends_its_step,
        "Cannot drop escalations",
        id="0048-definitions",
    ),
    pytest.param(
        "0004",
        _login_failures,
        "Cannot drop login failure counters",
        id="0005-login-counters",
    ),
    pytest.param(
        "0005",
        _revocation_receipt,
        "Cannot drop revocation receipts",
        id="0006-revocation-receipts",
    ),
    pytest.param(
        "0007",
        _login_attempt,
        "Cannot drop unfinished login attempts",
        id="0008-login-attempts",
    ),
    pytest.param(
        "0008",
        _device_grant,
        "Cannot drop unfinished device logins",
        id="0009-device-grants",
    ),
    pytest.param(
        "0038",
        _people_list,
        "Cannot drop people lists",
        id="0039-people-lists",
    ),
    pytest.param(
        "0039",
        _user_locale,
        "Cannot drop user languages",
        id="0040-user-locale",
    ),
    pytest.param(
        "0040",
        _user_preferences,
        "Cannot drop user preferences",
        id="0041-user-preferences",
    ),
    pytest.param(
        "0012",
        _deployment_receipt,
        "Cannot drop deployment receipts",
        id="0013-deployment-receipts",
    ),
    pytest.param(
        "0014",
        _command_receipt,
        "Cannot drop command receipts",
        id="0015-command-receipts",
    ),
]

# Target revision, seed for stored data, and the constraint that refuses it.
_CONSTRAINTS = [
    pytest.param(
        "0012",
        partial(_audit_event, event_type="DefinitionDeployed"),
        "system_event_type",
        id="0013-definition-events",
    ),
    pytest.param(
        "0014",
        partial(_run_event, event_type="TaskCreated"),
        "event_type",
        id="0015-task-events",
    ),
    pytest.param(
        "0015",
        partial(_audit_event, event_type="GroupCreated"),
        "system_event_type",
        id="0016-group-events",
    ),
    pytest.param(
        "0016",
        partial(_audit_event, event_type="UserDeactivated"),
        "system_event_type",
        id="0017-deactivation-events",
    ),
    pytest.param(
        "0017",
        partial(_audit_event, event_type="PasswordChanged"),
        "system_event_type",
        id="0018-password-events",
    ),
    pytest.param(
        "0026",
        partial(_activation, actor_source="starter", participant=None),
        "activation_kind_source",
        id="0027-starter-activations",
    ),
    pytest.param(
        "0027",
        partial(_activation, actor_source="field", participant=None),
        "activation_kind_source",
        id="0028-field-activations",
    ),
    pytest.param(
        "0033",
        _restored_definition,
        "definition_bundle_hash_key",
        id="0034-restored-definitions",
    ),
    pytest.param(
        "0035",
        _step_filter,
        "definition_declared_webhook_events",
        id="0036-step-filters",
    ),
    pytest.param(
        "0044",
        partial(_run, status="archived", completed_at=NOW),
        "run_completion",
        id="0045-archived-completed-runs",
    ),
    pytest.param(
        "0045",
        partial(_audit_event, event_type="ProcessRestored"),
        "system_event_type",
        id="0046-restored-processes",
    ),
    pytest.param(
        "0036",
        partial(_audit_event, event_type="WebhookCreated"),
        "system_event_type",
        id="0037-webhook-events",
    ),
]

# Every downgrade must also run on an empty database, including the 0023 and
# 0024 downgrades, which only pin a constraint.
_TARGETS = sorted(
    {case.values[0] for case in _GUARDS + _CONSTRAINTS} | {"0022", "0023", "0041"}
)


@pytest.mark.parametrize(("target", "seed", "message"), _GUARDS)
def test_downgrade_refuses_stored_data(
    session: Session,
    target: str,
    seed: Callable[[Session], object],
    message: str,
) -> None:
    seed(session)
    before = _schema(session.connection())
    with pytest.raises(DBAPIError, match=message), session.begin_nested():
        _downgrade(session, target)
    assert _schema(session.connection()) == before
    assert _revision(session.connection()) == "0048"


_CHECKED_TABLE = re.compile(r'FROM\s+"?(\w+)"?')
_EXCLUSIVE_LOCKS = (
    "SELECT c.relname FROM pg_locks l JOIN pg_class c ON c.oid = l.relation "
    "WHERE l.pid = pg_backend_pid() AND l.locktype = 'relation' "
    "AND l.mode = 'AccessExclusiveLock'"
)


@pytest.mark.parametrize(("target", "seed", "message"), _GUARDS)
def test_downgrade_guard_locks_tables_before_check(
    session: Session,
    target: str,
    seed: Callable[[Session], object],
    message: str,
) -> None:
    """Hold ACCESS EXCLUSIVE on each checked table before the check runs.

    Otherwise a row can be inserted between the check and the drop.
    """
    seed(session)
    connection = session.connection()
    checks: list[tuple[set[str], set[str]]] = []

    def record(
        _connection: Connection,
        cursor: DBAPICursor,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        if "DO $$" not in statement:
            return
        cursor.execute(_EXCLUSIVE_LOCKS)
        locked = {row[0] for row in cursor.fetchall()}
        checks.append((set(_CHECKED_TABLE.findall(statement)), locked))

    event.listen(connection, "before_cursor_execute", record)
    try:
        with pytest.raises(DBAPIError, match=message), session.begin_nested():
            _downgrade(session, target)
    finally:
        event.remove(connection, "before_cursor_execute", record)
    assert checks
    for tables, locked in checks:
        assert tables <= locked


@pytest.mark.parametrize(("target", "seed", "constraint"), _CONSTRAINTS)
def test_downgrade_refuses_rows_breaking_constraint(
    session: Session,
    target: str,
    seed: Callable[[Session], object],
    constraint: str,
) -> None:
    seed(session)
    before = _schema(session.connection())
    with pytest.raises(IntegrityError) as error, session.begin_nested():
        _downgrade(session, target)
    assert error.value.orig.diag.constraint_name == constraint
    assert _schema(session.connection()) == before
    assert _revision(session.connection()) == "0048"


@pytest.mark.parametrize("target", _TARGETS)
def test_downgrade_runs_without_stored_data(session: Session, target: str) -> None:
    before = _schema(session.connection())
    _downgrade(session, target)
    assert _revision(session.connection()) == target
    assert _schema(session.connection()) != before


def _ours(object_: object, name: str | None, type_: str, *_: object) -> bool:
    """Leave PgQueuer’s tables to the library, which owns their design (ADR-0020)."""
    return type_ != "table" or not (name or "").startswith("pgqueuer")


def test_head_matches_models(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "head")
    context = MigrationContext.configure(connection, opts={"include_object": _ours})
    assert compare_metadata(context, SQLModel.metadata) == []


def test_downgrade_refuses_restored_webhook_bindings(session: Session) -> None:
    """Bindings exist only before revision 0037, so seed them there."""
    _downgrade(session, "0036")
    session.connection().exec_driver_sql(
        "INSERT INTO webhook_binding VALUES "
        "('checklist', 'ping', 'https://example.org/hook', 'x', 'k1', now())"
    )
    with (
        pytest.raises(DBAPIError, match="Cannot drop webhook bindings"),
        session.begin_nested(),
    ):
        _downgrade(session, "0029")
    assert _revision(session.connection()) == "0036"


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


def test_people_list_upgrade_keeps_existing_participants(
    connection: Connection,
) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0038")
    connection.exec_driver_sql("""INSERT INTO "user" (id,display_name,is_active) VALUES
      ('00000000-0000-0000-0000-000000000001','Jane',true)""")
    connection.exec_driver_sql("""INSERT INTO definition (id,name,version,bundle_hash,deployed_by,deployed_at) VALUES
      ('00000000-0000-0000-0000-000000000002','checklist',1,'a','00000000-0000-0000-0000-000000000001','2026-01-01T00:00:00Z')""")
    connection.exec_driver_sql("""INSERT INTO definition_participant (definition_id,name,kind,ref) VALUES
      ('00000000-0000-0000-0000-000000000002','jane','person','00000000-0000-0000-0000-000000000001')""")
    command.upgrade(config, "0039")
    assert inspect(connection).has_table("definition_member")
    assert (
        connection.exec_driver_sql(
            "SELECT kind || ':' || ref::text FROM definition_participant"
        ).scalar_one()
        == "person:00000000-0000-0000-0000-000000000001"
    )
    command.downgrade(config, "0038")
    assert not inspect(connection).has_table("definition_member")
