"""The secrets key ring for webhook bindings, apart from the OIDC ring (ADR-0096)."""

import os
from base64 import b64encode
from json import dumps

import pytest
from pydantic import ValidationError

from prozesswerk.api.server import ServerSettings

KEY = b64encode(b"a" * 32).decode()
FEDERATION = {
    "PROZESSWERK_FEDERATION__KEYS__ACTIVE": "oidc",
    "PROZESSWERK_FEDERATION__KEYS__KEYS": dumps({"oidc": KEY}),
    "PROZESSWERK_FEDERATION__PROVIDER__ISSUER": "https://id.example.org",
    "PROZESSWERK_FEDERATION__PROVIDER__CLIENT_ID": "client",
    "PROZESSWERK_FEDERATION__PROVIDER__CLIENT_SECRET": "test-only",
    "PROZESSWERK_FEDERATION__PROVIDER__CALLBACK": "https://example.org/callback",
}


def _ring(prefix: str, active: str, keys: dict[str, str]) -> dict[str, str]:
    return {f"{prefix}__ACTIVE": active, f"{prefix}__KEYS": dumps(keys)}


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith("PROZESSWERK_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("PROZESSWERK_SESSION__SIGNING_KEY", "test-only-" * 4)
    monkeypatch.setenv("PROZESSWERK_SESSION__SESSION_TTL", "P1D")


def _set(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)


def test_secrets_ring_is_read_without_federation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set(monkeypatch, _ring("PROZESSWERK_SECRETS", "new", {"new": KEY}))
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
@pytest.mark.parametrize(
    "prefix", ["PROZESSWERK_SECRETS", "PROZESSWERK_FEDERATION__KEYS"]
)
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
