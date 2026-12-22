"""Seal webhook secrets under the key ring, bound to their binding (ADR-0054)."""

from base64 import b64decode, b64encode

import pytest
from pydantic import SecretStr

from prozesswerk.auth.credentials import CredentialKeys
from prozesswerk.notifications.bindings import (
    UnreadableBinding,
    new_secret,
    open_secret,
    seal,
)

KEYS = CredentialKeys(
    active="new",
    keys={
        "old": SecretStr(b64encode(b"o" * 32).decode()),
        "new": SecretStr(b64encode(b"n" * 32).decode()),
    },
)


def test_new_secrets_use_the_standard_webhooks_form() -> None:
    secret = new_secret()
    assert secret.startswith("whsec_")
    assert len(b64decode(secret.removeprefix("whsec_"))) == 32
    assert new_secret() != secret


def test_sealed_secret_opens_only_for_its_binding() -> None:
    secret = new_secret()
    key_id, sealed = seal(KEYS, "Finance", "finance", secret)
    assert key_id == "new"
    assert secret.encode() not in sealed
    assert open_secret(KEYS, "Finance", "finance", key_id, sealed) == secret
    with pytest.raises(UnreadableBinding):
        open_secret(KEYS, "Finance", "audit", key_id, sealed)
    with pytest.raises(UnreadableBinding):
        open_secret(KEYS, "Other", "finance", key_id, sealed)


def test_older_key_still_opens_a_secret_sealed_under_it() -> None:
    old = CredentialKeys(active="old", keys={"old": KEYS.keys["old"]})
    key_id, sealed = seal(old, "Finance", "finance", "whsec_x")
    assert open_secret(KEYS, "Finance", "finance", key_id, sealed) == "whsec_x"


def test_tampered_ciphertext_is_refused() -> None:
    key_id, sealed = seal(KEYS, "Finance", "finance", new_secret())
    tampered = sealed[:-1] + bytes([sealed[-1] ^ 1])
    with pytest.raises(UnreadableBinding):
        open_secret(KEYS, "Finance", "finance", key_id, tampered)
