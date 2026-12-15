"""Exercise the local bootstrap command using a restricted PostgreSQL login."""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier

import pytest
from argon2 import PasswordHasher, Type, extract_parameters
from sqlalchemy import Engine, create_engine, text
from sqlmodel import Session, select
from typer.testing import CliRunner

from prozesswerk.auth.bootstrap import AdministratorExists, bootstrap
from prozesswerk.auth.groups import effective_groups
from prozesswerk.cli import app
from prozesswerk.db.audit import SystemEvent, SystemEventType
from prozesswerk.db.identity import (
    Group,
    GroupMembership,
    Identity,
    LocalCredential,
    Source,
    User,
)

WHEN = datetime(2026, 12, 15, 8, 0, tzinfo=UTC)
PASSWORD = "disposable-test-passphrase"


def _invoke(username: str) -> tuple[int, str, str]:
    result = CliRunner().invoke(
        app,
        ["admin", "bootstrap", username],
        input=f"{PASSWORD}\n{PASSWORD}\n",
        catch_exceptions=False,
    )
    return result.exit_code, result.stdout, result.stderr


@pytest.mark.story("US-OPS-02")
def test_first_admin_and_t30_secret_handling(
    app_database: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="sqlalchemy.engine"):
        code, output, errors = _invoke("jane")
        assert code == 0, errors
        assert _invoke("alex")[0] != 0
    with Session(app_database) as session:
        user = session.exec(select(User)).one()
        assert user.is_active
        assert user.display_name == "jane"
        identity = session.exec(select(Identity)).one()
        assert (identity.provider, identity.subject, identity.user_id) == (
            "local",
            "jane",
            user.id,
        )
        assert effective_groups(session, user.id) == {"Administrators"}
        assert session.exec(select(GroupMembership.source)).one() == Source.local
        credential = session.exec(select(LocalCredential)).one()
        assert credential.user_id == user.id
        assert extract_parameters(credential.password_hash).type == Type.ID
        assert PasswordHasher().verify(credential.password_hash, PASSWORD)
        event = session.exec(select(SystemEvent)).one()
        assert event.type == SystemEventType.AdminBootstrapped
        assert event.actor == "runtime"
        assert event.payload == {"user_id": str(user.id)}
        assert event.schema_version == 1
        assert str(user.id) in output
        for secret in (PASSWORD, credential.password_hash):
            assert secret not in output + errors + caplog.text


def test_bootstrap_refuses_provider_admin(app_database: Engine) -> None:
    with Session(app_database) as session, session.begin():
        group = session.exec(select(Group)).one()
        user = User(display_name="Joe")
        session.add(user)
        session.flush()
        session.add(
            GroupMembership(user_id=user.id, group_id=group.id, source=Source.oidc)
        )
    code, _, errors = _invoke("jane")
    assert code == 1
    assert "already exists" in errors
    with Session(app_database) as session:
        assert session.exec(select(LocalCredential)).first() is None
        assert session.exec(select(SystemEvent)).first() is None


def test_simultaneous_bootstraps_have_one_winner(app_database: Engine) -> None:
    ready = Barrier(2, timeout=10)

    def attempt(name: str) -> bool:
        with Session(app_database) as session:
            try:
                with session.begin():
                    session.execute(text("SET LOCAL lock_timeout = '5s'"))
                    ready.wait()
                    bootstrap(session, name, PASSWORD, at=WHEN)
            except AdministratorExists:
                return False
            return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, ["jane", "alex"])) == [False, True]
    with Session(app_database) as session:
        assert session.exec(select(SystemEvent)).one().occurred_at == WHEN
        assert (
            session.exec(select(GroupMembership)).one().user_id
            == session.exec(select(User.id)).one()
        )


def test_bootstrap_rolls_back_if_audit_insert_fails(
    app_database: Engine, postgres: Engine
) -> None:
    owner = create_engine(postgres.url.set(database=app_database.url.database))
    try:
        with owner.begin() as conn:
            conn.exec_driver_sql("REVOKE INSERT ON system_event FROM prozesswerk_app")
    finally:
        owner.dispose()
    code, output, errors = _invoke("jane")
    assert code == 1
    assert "database" in errors
    assert PASSWORD not in output + errors
    with Session(app_database) as session:
        for model in (User, Identity, LocalCredential, GroupMembership, SystemEvent):
            assert session.exec(select(model)).first() is None


def test_bootstrap_refuses_username_collision(app_database: Engine) -> None:
    with Session(app_database) as session, session.begin():
        user = User(display_name="Jane")
        session.add(user)
        session.flush()
        session.add(Identity(user_id=user.id, provider="local", subject="jane"))
    code, _, errors = _invoke("jane")
    assert code == 1
    assert "username" in errors
    with Session(app_database) as session:
        assert session.exec(select(GroupMembership)).first() is None
        assert session.exec(select(User)).one().display_name == "Jane"
