"""The configured password minimum: its default, its bounds and startup checks."""

import pytest
from pydantic import ValidationError

from prozesswerk.api.server import ServerSettings
from prozesswerk.config.auth import AuthConfig

MINIMUM = "PROZESSWERK_AUTH__PASSWORD_MIN_LENGTH"


def test_default_minimum_is_twelve() -> None:
    assert AuthConfig().password_min_length == 12


@pytest.mark.parametrize("minimum", [1, 4096])
def test_bounds_are_accepted(minimum: int) -> None:
    assert AuthConfig(password_min_length=minimum).password_min_length == minimum


@pytest.mark.parametrize("minimum", [0, -1, 4097])
def test_minimum_outside_bounds_is_refused(minimum: int) -> None:
    with pytest.raises(ValidationError):
        AuthConfig(password_min_length=minimum)


@pytest.mark.parametrize("minimum", ["0", "4097"])
def test_server_refuses_to_start_with_invalid_minimum(
    minimum: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PROZESSWERK_SESSION__SIGNING_KEY", "test-only-" * 4)
    monkeypatch.setenv("PROZESSWERK_SESSION__SESSION_TTL", "P1D")
    monkeypatch.setenv(MINIMUM, minimum)
    with pytest.raises(ValidationError, match="password_min_length"):
        ServerSettings()


def test_server_reads_minimum_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROZESSWERK_SESSION__SIGNING_KEY", "test-only-" * 4)
    monkeypatch.setenv("PROZESSWERK_SESSION__SESSION_TTL", "P1D")
    monkeypatch.setenv(MINIMUM, "16")
    assert ServerSettings().auth.password_min_length == 16
