"""Exercise the development installer against a migrated database."""

import asyncio
import os
import sys
from pathlib import Path
from secrets import token_hex
from unittest.mock import ANY, AsyncMock, MagicMock, Mock

import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.auth.bootstrap import AdministratorExists
from prozesswerk.db.definitions import Definition
from prozesswerk.db.identity import User
from scripts import dev


def test_seed(app_database: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """The example installs once, without duplicate accounts on retry."""
    password = token_hex(24)
    monkeypatch.setenv("PROZESSWERK_SESSION__SIGNING_KEY", token_hex(32))
    monkeypatch.setenv("PROZESSWERK_SESSION__SESSION_TTL", "P1D")
    monkeypatch.setenv("PROZESSWERK_AUTH__LOCAL_ENABLED", "true")
    monkeypatch.setenv(
        "PROZESSWERK_AUTH__LIMITS", '{"per_username":5,"per_ip":30,"window":"PT5M"}'
    )
    asyncio.run(dev.seed(password))
    with pytest.raises(AdministratorExists):
        asyncio.run(dev.seed(password))
    with Session(app_database) as db:
        assert len(db.exec(select(User)).all()) == 8
        assert len(db.exec(select(Definition)).all()) == 1


def test_start_uses_named_development_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use the same database for provisioning, migrations and application access."""
    monkeypatch.chdir(tmp_path)
    Path(".dev").mkdir()
    podman = Mock(return_value="dev-container")
    monkeypatch.setattr(dev, "_podman", podman)
    monkeypatch.setattr(dev, "token_hex", lambda _: "dev-password")
    monkeypatch.setenv("POSTGRES_PASSWORD", "unused")
    migrate = Mock()
    monkeypatch.setattr(dev.subprocess, "run", migrate)

    dev._start()

    assert "POSTGRES_DB=prozesswerk_dev" in podman.call_args_list[0].args
    podman.assert_any_call(
        "exec",
        "-i",
        "dev-container",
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
    for role in ("runtime", "reader"):
        assert dev._url(role) == (
            f"postgresql+psycopg://{role}:dev-password@127.0.0.1:15433/prozesswerk_dev"
        )


def test_scenarios_use_the_running_database_without_a_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Populate through the API, with the database running and no server started."""
    monkeypatch.chdir(tmp_path)
    Path(".dev").mkdir()
    Path(".dev/container").write_text("dev-container")
    Path(".dev/password").write_text("dev-password\n")
    Path(".dev/key").write_text("dev-signing-key\n")
    monkeypatch.setattr(sys, "argv", ["dev", "scenarios"])
    monkeypatch.setattr(os, "environ", {})
    monkeypatch.setattr(os, "umask", Mock())
    monkeypatch.setattr(
        dev,
        "_podman",
        Mock(side_effect=lambda *args: "true" if "info" in args else "running"),
    )
    monkeypatch.setattr(dev, "_url", lambda role: f"dev-database-{role}")
    start = Mock()
    monkeypatch.setattr(dev, "_start", start)
    populate = AsyncMock(return_value=True)
    monkeypatch.setattr(dev, "populate", populate)

    dev._main()

    start.assert_not_called()
    populate.assert_awaited_once_with("dev-password")
    assert capsys.readouterr().out == "Scenario runs created.\n"


def test_start_passes_federation_only_to_the_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    Path(".dev").mkdir()
    Path(".dev/key").write_text("dev-signing-key")
    monkeypatch.setattr(sys, "argv", ["dev", "start"])
    federation = {
        "PROZESSWERK_FEDERATION": '{"provider":{}}',
        "PROZESSWERK_FEDERATION__PROVIDER__DEV_ALLOW_HTTP_LOCALHOST": "true",
    }
    monkeypatch.setattr(
        os,
        "environ",
        {
            **federation,
            "PROZESSWERK_DATABASE_URL": "external-database",
            "prozesswerk_session__signing_key": "external-key",
            "PROZESSWERK_FEDERATION_OTHER": "not-federation",
        },
    )
    monkeypatch.setattr(os, "umask", Mock())
    monkeypatch.setattr(dev, "_podman", Mock(return_value="true"))
    setup_env = {}
    monkeypatch.setattr(dev, "_start", lambda: setup_env.update(os.environ))
    monkeypatch.setattr(dev, "_url", lambda role: f"dev-database-{role}")
    server = MagicMock()
    server.return_value.__enter__.return_value.poll.return_value = 0
    server.return_value.__enter__.return_value.returncode = 0
    monkeypatch.setattr(dev.subprocess, "Popen", server)

    dev._main()

    assert setup_env == {}
    server_env = server.call_args.kwargs["env"]
    assert {name: server_env[name] for name in federation} == federation
    assert server_env["PROZESSWERK_DATABASE_URL"] == "dev-database-runtime"
    assert server_env["PROZESSWERK_SESSION__SIGNING_KEY"] == "dev-signing-key"
    assert server_env["PROZESSWERK_AUTH__LOCAL_ENABLED"] == "true"
    assert "prozesswerk_session__signing_key" not in server_env
    assert "PROZESSWERK_FEDERATION_OTHER" not in server_env
