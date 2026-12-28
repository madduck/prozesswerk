"""The name of a branch's test database and the checks before a run."""

import re

import pytest

from scripts import run_tests


@pytest.mark.parametrize(
    "branch", ["main", "feature/dev-setup", "Größe & Zahl", "x" * 200, "日本"]
)
def test_database_name_is_a_plain_identifier_that_leaves_room(branch: str) -> None:
    name = run_tests.database_name(branch)
    assert re.fullmatch(r"prozesswerk_test_[a-z0-9_]+", name)
    assert len(name + "_blank_app") <= 63
    assert name == run_tests.database_name(branch)


def test_similar_branches_get_different_databases() -> None:
    branches = ["a/b", "a-b", "A/b", "x" * 100, "x" * 101]
    assert len({run_tests.database_name(branch) for branch in branches}) == 5


def test_different_role_passwords_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    for role in ("ADMIN", "MIGRATOR", "RUNTIME", "READER"):
        monkeypatch.setenv(f"PROZESSWERK_DB_{role}_PASSWORD", f"secret-{role}")
    with pytest.raises(SystemExit) as exc:
        run_tests._main()
    assert "one password" in str(exc.value)
    assert "secret" not in str(exc.value)
