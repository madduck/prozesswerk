"""Check that every command group explains itself in its help text."""

import pytest
from typer.testing import CliRunner

from prozesswerk.cli import app


@pytest.mark.parametrize(
    ("group", "summary"),
    [
        ("admin", "Set up the server as an administrator."),
        ("users", "Manage local user accounts."),
        ("groups", "Manage groups and their memberships."),
        ("definitions", "Deploy and inspect process definitions."),
        ("directory", "List the people and groups that a process can name."),
        ("runs", "Start, follow and inspect runs."),
        ("tasks", "List, show and submit your tasks."),
        ("sessions", "Manage user sessions."),
        ("webhooks", "Manage the webhooks that definitions use."),
        ("system-events", "Read the administrator audit log."),
        ("completion", "Install or print the shell completion script."),
    ],
)
def test_group_help_shows_summary(group: str, summary: str) -> None:
    result = CliRunner().invoke(app, [group, "--help"], catch_exceptions=False)
    assert result.exit_code == 0
    assert summary in result.output


@pytest.mark.parametrize("command", ["login", "whoami", "logout"])
def test_session_commands_only_exist_under_auth(command: str) -> None:
    assert CliRunner().invoke(app, [command]).exit_code == 2
    result = CliRunner().invoke(app, ["auth", "--help"], catch_exceptions=False)
    assert command in result.output
