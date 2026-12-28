"""Check that pwk --version prints the version in the package metadata."""

from importlib.metadata import version

from typer.testing import CliRunner

from prozesswerk.cli import app


def test_version_flag_prints_the_metadata_version_and_exits() -> None:
    result = CliRunner().invoke(app, ["--version"], catch_exceptions=False)
    assert result.exit_code == 0
    assert result.output == f"pwk {version('prozesswerk')}\n"
