"""Seal webhook secrets under the key ring, bound to their webhook and field (ADR-0054)."""

from base64 import b64decode, b64encode

import pytest
from pydantic import SecretStr

from prozesswerk.auth.credentials import CredentialKeys
from prozesswerk.db.notifications import WebhookValue
from prozesswerk.notifications.registry import (
    UnreadableSecret,
    new_secret,
    open_value,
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


def _row(keys: CredentialKeys, secret: str) -> WebhookValue:
    key_id, sealed = seal(keys, "finance", "header", "x-key", secret)
    return WebhookValue(
        webhook_name="finance",
        kind="header",
        name="x-key",
        key_id=key_id,
        ciphertext=sealed,
    )


def test_sealed_value_opens_only_for_its_webhook_and_field() -> None:
    row = _row(KEYS, "secret")
    assert row.key_id == "new"
    assert row.ciphertext is not None and b"secret" not in row.ciphertext
    assert open_value(KEYS, row) == "secret"
    for field, value in [("webhook_name", "audit"), ("kind", "query"), ("name", "x")]:
        other = _row(KEYS, "secret")
        setattr(other, field, value)
        with pytest.raises(UnreadableSecret):
            open_value(KEYS, other)


def test_older_key_still_opens_a_value_sealed_under_it() -> None:
    old = CredentialKeys(active="old", keys={"old": KEYS.keys["old"]})
    assert open_value(KEYS, _row(old, "secret")) == "secret"


def test_tampered_ciphertext_is_refused() -> None:
    row = _row(KEYS, "secret")
    assert row.ciphertext is not None
    row.ciphertext = row.ciphertext[:-1] + bytes([row.ciphertext[-1] ^ 1])
    with pytest.raises(UnreadableSecret):
        open_value(KEYS, row)
