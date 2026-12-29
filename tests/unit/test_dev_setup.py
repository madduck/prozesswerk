"""The development environment file and the migration login, without a database."""

import re
import subprocess
from importlib.metadata import entry_points

import pytest

from prozesswerk.api.server import ServerSettings
from prozesswerk.config.environment import VARIABLES
from prozesswerk.db.engine import reader_url, runtime_url
from scripts import migrate

ROOT = migrate.ROOT
ENV_FILE = ROOT / "env.example"


@pytest.fixture
def example_env(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Load env.example as a shell does, into an environment without its names."""
    output = subprocess.run(
        ["sh", "-c", "set -aeu; . ./env.example; env -0"],
        cwd=ROOT,
        env={},
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    env = dict(entry.split("=", 1) for entry in output.split("\0") if entry)
    env = {k: v for k, v in env.items() if k.startswith("PROZESSWERK_")}
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return env


def test_env_example_starts_the_engine_on_the_development_database(
    example_env: dict[str, str],
) -> None:
    settings = ServerSettings()
    assert settings.auth.local_enabled
    assert settings.federation is None
    assert (
        len(example_env["PROZESSWERK_DB_SEED_PASSWORD"])
        >= settings.auth.password_min_length
    )
    reader = reader_url()
    assert reader is not None
    for url, login in ((runtime_url(), "runtime"), (reader, "reader")):
        assert url.username == login
        assert url.password == example_env[f"PROZESSWERK_DB_{login.upper()}_PASSWORD"]
        assert url.host == "127.0.0.1"
        assert str(url.port) == example_env["PROZESSWERK_DB_PORT"]
        assert url.database == example_env["PROZESSWERK_DB_NAME"]


def test_env_example_lists_every_variable_of_the_deployment() -> None:
    listed = set(
        re.findall(r"^#?([A-Z_]+)=", ENV_FILE.read_text("utf-8"), re.MULTILINE)
    )
    used = set(VARIABLES)
    for name in ("deploy/compose.yaml", "deploy/compose.dev.yaml"):
        used |= set(re.findall(r"\$\{([A-Z_]+)", (ROOT / name).read_text("utf-8")))
    operations = (ROOT / "docs/operations.md").read_text("utf-8")
    used |= set(re.findall(r"\bPROZESSWERK_[A-Z_]*[A-Z]\b", operations))
    # The URLs are for special cases.
    used -= {"PROZESSWERK_DATABASE_URL", "PROZESSWERK_DATA_DATABASE_URL"}
    assert used - listed == set()


def test_compose_passes_every_setting_to_the_engine() -> None:
    compose = (ROOT / "deploy/compose.yaml").read_text("utf-8")
    passed = set(re.findall(r"^      (PROZESSWERK_[A-Z_]+):", compose, re.MULTILINE))
    assert VARIABLES.keys() - passed == set()


def test_login_url_replaces_the_login(example_env: dict[str, str]) -> None:
    url = migrate.login_url("migrator", "PROZESSWERK_DB_MIGRATOR_PASSWORD")
    runtime = runtime_url()
    assert url.username == "migrator"
    assert (url.host, url.port, url.database) == (
        runtime.host,
        runtime.port,
        runtime.database,
    )


def test_login_url_names_a_missing_variable(
    example_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PROZESSWERK_DB_MIGRATOR_PASSWORD")
    with pytest.raises(SystemExit, match="PROZESSWERK_DB_MIGRATOR_PASSWORD is not set"):
        migrate.login_url("migrator", "PROZESSWERK_DB_MIGRATOR_PASSWORD")


def test_login_url_does_not_repeat_an_invalid_url(
    example_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PROZESSWERK_DATABASE_URL", "secret-value")
    with pytest.raises(SystemExit) as exc:
        migrate.login_url("migrator", "PROZESSWERK_DB_MIGRATOR_PASSWORD")
    assert "secret-value" not in str(exc.value)


def test_every_command_of_a_checkout_loads() -> None:
    commands = {
        command.name: command.load()
        for command in entry_points(group="console_scripts")
        if command.value.startswith("scripts.")
    }
    assert commands["pwk_migrate"] is migrate.main
    assert commands.keys() == {
        "pwk_check_stories",
        "pwk_db",
        "pwk_migrate",
        "pwk_run_tests",
        "pwk_sso",
    }
