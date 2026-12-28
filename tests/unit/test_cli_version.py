"""Check that pwk --version reports the version that git describes."""

import subprocess
from importlib.metadata import version as installed_version
from pathlib import Path

from typer.testing import CliRunner

from prozesswerk.cli import app, describe_version


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "commit.gpgsign=false", *args],
        check=True,
        capture_output=True,
    )


def test_version_is_the_tag_of_the_checkout(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    (tmp_path / "f").write_text("one\n")
    _git(tmp_path, "add", "f")
    _git(
        tmp_path,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.org",
        "commit",
        "-q",
        "-m",
        "one",
    )
    _git(tmp_path, "tag", "v1.2.3")
    assert describe_version(tmp_path) == "1.2.3"

    (tmp_path / "f").write_text("two\n")
    assert describe_version(tmp_path) == "1.2.3-dirty"


def test_version_comes_from_metadata_without_a_checkout(tmp_path: Path) -> None:
    assert describe_version(tmp_path) == installed_version("prozesswerk")


def test_version_flag_prints_the_version_and_exits() -> None:
    result = CliRunner().invoke(app, ["--version"], catch_exceptions=False)
    assert result.exit_code == 0
    assert result.output == f"pwk {describe_version()}\n"
