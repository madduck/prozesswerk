"""Server settings from the flat environment variables (ADR-0136)."""

from datetime import timedelta

import pytest
from pydantic_settings import SettingsError

from prozesswerk.api.server import ServerSettings
from prozesswerk.config.environment import read_section


def test_session_and_login_variables_reach_their_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, value in {
        "SESSION_SIGNING_KEY": "test-only-" * 4,
        "SESSION_TTL": "PT8H",
        "LOCALAUTH_ENABLED": "true",
        "LOCALAUTH_LIMITS": '{"per_username":3,"per_ip":5,"window":"PT1M"}',
        "LOCALAUTH_PASSWORD_MIN_LENGTH": "16",
        "BROWSER_ORIGINS": '["https://ui.example.org"]',
        "WEBSOCKET_ORIGINS": '["https://live.example.org"]',
        "IDEMPOTENCY_RETENTION": "PT48H",
    }.items():
        monkeypatch.setenv(f"PROZESSWERK_{name}", value)
    settings = ServerSettings()
    assert settings.session.signing_key.get_secret_value() == b"test-only-" * 4
    assert settings.session.session_ttl == timedelta(hours=8)
    assert settings.auth.local_enabled is True
    assert (settings.auth.limits.per_username, settings.auth.limits.per_ip) == (3, 5)
    assert settings.auth.password_min_length == 16
    assert settings.auth.browser_origins == {"https://ui.example.org"}
    assert settings.auth.websocket_origins == {"https://live.example.org"}
    assert settings.cleanup is not None
    assert settings.cleanup.idempotency_retention == timedelta(days=2)


def test_nested_names_are_not_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROZESSWERK_AUTH__LOCAL_ENABLED", "true")
    monkeypatch.setenv("PROZESSWERK_AUTH__PASSWORD_MIN_LENGTH", "16")
    assert read_section("auth") == {}


def test_malformed_json_is_reported_by_name_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PROZESSWERK_LOCALAUTH_LIMITS", "secret-value")
    with pytest.raises(SettingsError) as exc:
        read_section("auth")
    assert "secret-value" not in str(exc.value)
    assert "PROZESSWERK_LOCALAUTH_LIMITS" in str(exc.value)


@pytest.mark.parametrize("value", [None, "P1W"])
def test_sessions_last_a_week_by_default(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    monkeypatch.setenv("PROZESSWERK_SESSION_SIGNING_KEY", "test-only-" * 4)
    if value is not None:
        monkeypatch.setenv("PROZESSWERK_SESSION_TTL", value)
    assert ServerSettings().session.session_ttl == timedelta(days=7)


def test_limits_have_defaults_that_can_change_one_by_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PROZESSWERK_SESSION_SIGNING_KEY", "test-only-" * 4)
    limits = ServerSettings().auth.limits
    assert (limits.per_username, limits.per_ip) == (5, 30)
    assert limits.window == timedelta(minutes=5)
    monkeypatch.setenv("PROZESSWERK_LOCALAUTH_LIMITS", '{"per_ip":100}')
    limits = ServerSettings().auth.limits
    assert (limits.per_username, limits.per_ip) == (5, 100)
