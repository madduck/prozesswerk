"""Parse the development flag from its one variable (ADR-0095)."""

import pytest

from prozesswerk.config.dev import allow_http_localhost


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "YES", "on", "On"])
def test_truthy_values_enable_the_flag(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST", value)
    assert allow_http_localhost() is True


@pytest.mark.parametrize(
    "value", ["0", "false", "no", "", " true", "enabled", "truthy", "2", "off"]
)
def test_other_values_disable_the_flag(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST", value)
    assert allow_http_localhost() is False


def test_unset_disables_the_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST", raising=False)
    assert allow_http_localhost() is False
