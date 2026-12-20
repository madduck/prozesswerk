"""Check that shell completion is a subcommand group, not root flags."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from prozesswerk.cli import app


def test_root_help_has_no_completion_flags() -> None:
    result = CliRunner().invoke(app, ["--help"], catch_exceptions=False)
    assert result.exit_code == 0
    assert "--install-completion" not in result.output
    assert "--show-completion" not in result.output
    assert "completion" in result.output


@pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
def test_show_prints_script_for_shell(shell: str) -> None:
    result = CliRunner().invoke(
        app, ["completion", "show", shell], catch_exceptions=False
    )
    assert result.exit_code == 0
    assert "_PWK_COMPLETE" in result.output
    assert "pwk" in result.output


def test_show_rejects_unknown_shell() -> None:
    result = CliRunner().invoke(
        app, ["completion", "show", "tcsh"], catch_exceptions=False
    )
    assert result.exit_code == 1
    assert "not supported" in result.output


def test_install_writes_script_under_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    result = CliRunner().invoke(
        app, ["completion", "install", "bash"], catch_exceptions=False
    )
    assert result.exit_code == 0
    assert "Installed bash completion" in result.output
    assert "_PWK_COMPLETE" in (tmp_path / ".bash_completions" / "pwk.sh").read_text()
