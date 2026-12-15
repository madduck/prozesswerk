"""Check bootstrap input handling without live database credentials."""

import pytest
from typer.testing import CliRunner

from prozesswerk.cli import app


@pytest.mark.parametrize("username", ["", " jane", "jane "])
def test_invalid_username_stops_before_prompt(username: str) -> None:
    result = CliRunner().invoke(
        app, ["admin", "bootstrap", username], catch_exceptions=False
    )
    assert result.exit_code == 2
    assert "Password" not in result.output


@pytest.mark.parametrize("answers", ["\n\n", "first entry\ndifferent entry\n"])
def test_requires_matching_nonempty_password(
    answers: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PROZESSWERK_DATABASE_URL", raising=False)
    result = CliRunner().invoke(
        app, ["admin", "bootstrap", "jane"], input=answers, catch_exceptions=False
    )
    assert result.exit_code != 0
    assert "first entry" not in result.output
    assert "different entry" not in result.output
    assert "database" not in result.output


def test_bootstrap_refuses_credentials_that_cannot_log_in() -> None:
    result = CliRunner().invoke(
        app,
        ["admin", "bootstrap", "jane"],
        input=("x" * 4097 + "\n") * 2,
        catch_exceptions=False,
    )
    assert result.exit_code == 2
    assert "x" * 100 not in result.output


def test_connection_settings_are_not_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "PROZESSWERK_DATABASE_URL",
        "postgresql+psycopg://user:secret@example.org:invalid/db",
    )
    result = CliRunner().invoke(
        app,
        ["admin", "bootstrap", "jane"],
        input="example\nexample\n",
        catch_exceptions=False,
    )
    assert result.exit_code == 1
    assert "database" in result.stderr
    assert "secret" not in result.output
    assert "example" not in result.output
