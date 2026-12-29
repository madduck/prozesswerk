"""The secrets key ring for webhook bindings, apart from the OIDC ring (ADR-0096)."""

import os
from base64 import b64encode
from json import dumps

import pytest
from pydantic import ValidationError

from prozesswerk.api.server import ServerSettings

KEY = b64encode(b"a" * 32).decode()
FEDERATION = {
    "PROZESSWERK_OIDC_ACTIVE_KEY": "oidc",
    "PROZESSWERK_OIDC_KEYS": dumps({"oidc": KEY}),
    "PROZESSWERK_OIDC_ISSUER": "https://id.example.org",
    "PROZESSWERK_OIDC_CLIENT_ID": "client",
    "PROZESSWERK_OIDC_CLIENT_SECRET": "test-only",
}


def _ring(prefix: str, active: str, keys: dict[str, str]) -> dict[str, str]:
    return {f"{prefix}ACTIVE_KEY": active, f"{prefix}KEYS": dumps(keys)}


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith("PROZESSWERK_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("PROZESSWERK_SESSION_SIGNING_KEY", "test-only-" * 4)
    monkeypatch.setenv("PROZESSWERK_SESSION_TTL", "P1D")


def _set(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)


def test_secrets_ring_is_read_without_federation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set(monkeypatch, _ring("PROZESSWERK_WEBHOOKS_", "new", {"new": KEY}))
    settings = ServerSettings()
    assert settings.secrets is not None
    assert settings.secrets.active == "new"
    assert settings.federation is None


def test_federation_does_not_supply_the_secrets_ring(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set(monkeypatch, FEDERATION)
    settings = ServerSettings()
    assert settings.federation is not None
    assert settings.secrets is None


def test_every_oidc_variable_reaches_its_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set(
        monkeypatch,
        FEDERATION
        | {
            "PROZESSWERK_OIDC_SCOPE": "openid",
            "PROZESSWERK_OIDC_GROUPS_CLAIM": "roles",
            "PROZESSWERK_OIDC_AUTOCREATE_GROUPS": "true",
        },
    )
    federation = ServerSettings().federation
    assert federation is not None
    assert federation.provider.issuer == "https://id.example.org"
    assert federation.provider.client_id == "client"
    assert federation.provider.client_secret.get_secret_value() == "test-only"
    assert federation.provider.scope == "openid"
    assert federation.keys.active == "oidc"
    assert federation.groups.groups_claim == "roles"
    assert federation.groups.autocreate_groups is True


@pytest.mark.parametrize("prefix", ["PROZESSWERK_WEBHOOKS_", "PROZESSWERK_OIDC_"])
def test_a_single_key_is_the_active_one(
    monkeypatch: pytest.MonkeyPatch, prefix: str
) -> None:
    _set(monkeypatch, FEDERATION | {f"{prefix}KEYS": dumps({"only": KEY})})
    monkeypatch.delenv("PROZESSWERK_OIDC_ACTIVE_KEY")
    settings = ServerSettings()
    if prefix == "PROZESSWERK_OIDC_":
        assert settings.federation is not None
        assert settings.federation.keys.active == "only"
    else:
        assert settings.secrets is not None
        assert settings.secrets.active == "only"


@pytest.mark.parametrize("keys", [{}, {"old": KEY, "new": KEY}])
def test_without_a_single_key_the_active_one_must_be_named(
    monkeypatch: pytest.MonkeyPatch, keys: dict[str, str]
) -> None:
    monkeypatch.setenv("PROZESSWERK_WEBHOOKS_KEYS", dumps(keys))
    with pytest.raises(ValidationError, match="missing_active_key"):
        ServerSettings()


def test_nested_federation_variables_are_not_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PROZESSWERK_FEDERATION__PROVIDER__CLIENT_ID", "client")
    assert ServerSettings().federation is None


def test_the_nested_secrets_variables_are_not_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set(monkeypatch, {"PROZESSWERK_SECRETS__ACTIVE": "new"})
    assert ServerSettings().secrets is None


def test_half_a_secrets_ring_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROZESSWERK_WEBHOOKS_ACTIVE_KEY", "new")
    with pytest.raises(ValidationError):
        ServerSettings()


def test_secrets_ring_is_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ServerSettings().secrets is None


@pytest.mark.parametrize(
    ("active", "keys"),
    [
        ("new", {"new": "not-base64!"}),
        ("new", {"new": b64encode(b"a" * 31).decode()}),
        ("gone", {"new": KEY}),
    ],
)
@pytest.mark.parametrize("prefix", ["PROZESSWERK_WEBHOOKS_", "PROZESSWERK_OIDC_"])
def test_both_rings_refuse_the_same_bad_keys(
    monkeypatch: pytest.MonkeyPatch,
    prefix: str,
    active: str,
    keys: dict[str, str],
) -> None:
    _set(monkeypatch, FEDERATION | _ring(prefix, active, keys))
    with pytest.raises(ValidationError) as exc:
        ServerSettings()
    for value in keys.values():
        assert value not in str(exc.value)
