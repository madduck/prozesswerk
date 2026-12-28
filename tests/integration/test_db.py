"""Exercise the development database script against a migrated database."""

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from secrets import token_hex
from unittest.mock import ANY, AsyncMock, Mock

import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.auth.bootstrap import AdministratorExists
from prozesswerk.db.definitions import Definition
from prozesswerk.db.identity import User
from scripts import db


def test_seed(app_database: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """The example installs once, without duplicate accounts on retry."""
    password = token_hex(24)
    monkeypatch.setenv("PROZESSWERK_SESSION__SIGNING_KEY", token_hex(32))
    monkeypatch.setenv("PROZESSWERK_SESSION__SESSION_TTL", "P1D")
    monkeypatch.setenv("PROZESSWERK_AUTH__LOCAL_ENABLED", "true")
    monkeypatch.setenv(
        "PROZESSWERK_AUTH__LIMITS", '{"per_username":5,"per_ip":30,"window":"PT5M"}'
    )
    asyncio.run(db.seed(password))
    with pytest.raises(AdministratorExists):
        asyncio.run(db.seed(password))
    with Session(app_database) as db_session:
        assert len(db_session.exec(select(User)).all()) == 8
        assert len(db_session.exec(select(Definition)).all()) == 1


def test_init_uses_named_development_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use the same database for provisioning, migrations and application access."""
    monkeypatch.chdir(tmp_path)
    Path(".dev").mkdir()
    compose = Mock(return_value="")
    monkeypatch.setattr(db, "_compose", compose)
    monkeypatch.setattr(db, "token_hex", lambda _: "dev-password")
    migrate = Mock()
    monkeypatch.setattr(db.subprocess, "run", migrate)

    db._init()

    compose.assert_any_call("up", "--detach", "--wait", "postgres")
    compose.assert_any_call(
        "exec",
        "-T",
        "postgres",
        "psql",
        "-U",
        "postgres",
        "-d",
        "prozesswerk_dev",
        "-v",
        "ON_ERROR_STOP=1",
        "-1",
        "-f",
        "-",
        sql=ANY,
    )
    assert migrate.call_args.kwargs["env"]["PROZESSWERK_DATABASE_URL"] == (
        "postgresql+psycopg://migrator:dev-password@127.0.0.1:15433/prozesswerk_dev"
    )
    # The database tests need one password for the superuser and every role.
    for role in ("postgres", "runtime", "reader"):
        assert db._url(role) == (
            f"postgresql+psycopg://{role}:dev-password@127.0.0.1:15433/prozesswerk_dev"
        )


def test_init_refuses_an_existing_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second init must not replace the roles and passwords of the first."""
    monkeypatch.chdir(tmp_path)
    Path(".dev").mkdir()
    monkeypatch.setattr(db, "_compose", Mock(return_value="existing-container"))

    with pytest.raises(SystemExit, match="The database exists"):
        db._init()


def test_server_env_survives_a_shell_round_trip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sourcing the file gives the API its settings, including JSON with quotes."""
    monkeypatch.chdir(tmp_path)
    Path(".dev").mkdir()
    for role in ("runtime", "reader"):
        Path(f".dev/{role}").write_text("role-password\n")
    Path(".dev/key").write_text("signing-key\n")

    db._write_server_env()

    shell = '. ./.dev/server.env; printf "%s\\n" "$PROZESSWERK_AUTH__LIMITS" "$PROZESSWERK_SESSION__SIGNING_KEY"'
    output = subprocess.run(
        ["sh", "-c", shell], capture_output=True, text=True, check=True
    ).stdout
    assert output.splitlines() == [
        '{"per_username":5,"per_ip":30,"window":"PT5M"}',
        "signing-key",
    ]


def test_compose_prefers_podman_and_falls_back_to_docker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Use `podman compose` when it works, otherwise `docker compose`."""
    monkeypatch.setattr(db.shutil, "which", lambda name: f"/usr/bin/{name}")
    probes: list[list[str]] = []

    def run(argv: list[str], **_: object) -> Mock:
        probes.append(argv)
        return Mock(returncode=1 if argv[0] == "podman" else 0)

    monkeypatch.setattr(db.subprocess, "run", run)
    assert db._compose_command() == ["docker", "compose"]
    assert probes == [
        ["podman", "compose", "version"],
        ["docker", "compose", "version"],
    ]

    probes.clear()
    monkeypatch.setattr(
        db.subprocess,
        "run",
        lambda argv, **_: probes.append(argv) or Mock(returncode=0),
    )
    assert db._compose_command() == ["podman", "compose"]
    assert probes == [["podman", "compose", "version"]]


def test_server_env_holds_no_secret_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file reads the secrets from .dev/ when sourced, so it stores none."""
    monkeypatch.chdir(tmp_path)
    Path(".dev").mkdir()
    for role in ("runtime", "reader"):
        Path(f".dev/{role}").write_text("role-password\n")
    Path(".dev/key").write_text("signing-key\n")

    db._write_server_env()

    text = Path(".dev/server.env").read_text()
    assert "role-password" not in text
    assert "signing-key" not in text
    shell = '. ./.dev/server.env; printf "%s\\n" "$PROZESSWERK_DATABASE_URL" "$PROZESSWERK_SESSION__SIGNING_KEY"'
    output = subprocess.run(
        ["sh", "-c", shell], capture_output=True, text=True, check=True
    ).stdout
    assert output.splitlines() == [
        "postgresql+psycopg://runtime:role-password@127.0.0.1:15433/prozesswerk_dev",
        "signing-key",
    ]


def test_scenarios_use_the_running_database_without_a_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Populate through the API, with the database running and no server started."""
    monkeypatch.chdir(tmp_path)
    Path(".dev").mkdir()
    Path(".dev/password").write_text("dev-password\n")
    Path(".dev/key").write_text("dev-signing-key\n")
    monkeypatch.setattr(sys, "argv", ["db", "scenarios"])
    monkeypatch.setattr(os, "environ", {})
    monkeypatch.setattr(os, "umask", Mock())
    monkeypatch.setattr(db, "_compose", Mock(return_value="running-container"))
    monkeypatch.setattr(db, "_url", lambda role: f"dev-database-{role}")
    init = Mock()
    monkeypatch.setattr(db, "_init", init)
    populate = AsyncMock(return_value=True)
    monkeypatch.setattr(db, "populate", populate)

    db._main()

    init.assert_not_called()
    populate.assert_awaited_once_with("dev-password")
    assert capsys.readouterr().out == "Scenario runs created.\n"
