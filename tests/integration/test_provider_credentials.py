"""Server-only provider credentials, integrity and revocation."""

from base64 import b64encode
from datetime import timedelta

import pytest
from cryptography.exceptions import InvalidTag
from pydantic import SecretStr, ValidationError
from sqlmodel import Session, select

from prozesswerk.auth.credentials import (
    CredentialKeys,
    expire_credentials,
    open_credential,
    seal_credential,
)
from prozesswerk.auth.sessions import logout, refresh_local, revoke_user_sessions
from prozesswerk.db.identity import Group, GroupMembership, Source
from prozesswerk.db.sessions import LoginSession, ProviderCredential

from .test_sessions import CONFIG, NOW, _issue

KEYS = CredentialKeys(
    active="old", keys={"old": SecretStr(b64encode(b"a" * 32).decode())}
)
PROVIDER = "oidc:https://example.org"
TOKEN = "test-provider-refresh-secret"


def test_credential_rotation_and_binding(session: Session) -> None:
    _, _, access = _issue(session)
    row = session.get(LoginSession, access.session_id)
    row.provider = PROVIDER
    sealed = seal_credential(KEYS, row, TOKEN)
    session.add(sealed)
    session.flush()
    session.expire_all()
    assert TOKEN.encode() not in sealed.ciphertext
    assert "ciphertext" not in sealed.model_dump()
    assert sealed.ciphertext != seal_credential(KEYS, row, TOKEN).ciphertext
    rotated = CredentialKeys(
        active="new",
        keys={**KEYS.keys, "new": SecretStr(b64encode(b"b" * 32).decode())},
    )
    replacement = seal_credential(rotated, row, open_credential(rotated, row, sealed))
    assert replacement.key_id == "new"
    assert open_credential(rotated, row, replacement) == TOKEN
    with pytest.raises(KeyError):
        open_credential(KEYS, row, replacement)
    _, _, other = _issue(session)
    second = session.get(LoginSession, other.session_id)
    second.provider = PROVIDER
    with pytest.raises(InvalidTag):
        open_credential(rotated, second, sealed)
    row.provider = "oidc:https://another.example.org"
    with pytest.raises(InvalidTag):
        open_credential(rotated, row, sealed)
    row.provider = PROVIDER
    sealed.ciphertext = sealed.ciphertext[:-1] + bytes([sealed.ciphertext[-1] ^ 1])
    with pytest.raises(InvalidTag):
        open_credential(KEYS, row, sealed)


def test_key_validation_requires_active_key() -> None:
    with pytest.raises(ValidationError, match="missing_active_key"):
        CredentialKeys(active="a", keys={})


@pytest.mark.parametrize("value", ["not-base64!", "clé", "YWJj"])
def test_key_validation_explains_encoding_and_length(value: str) -> None:
    with pytest.raises(
        ValidationError,
        match="Each OIDC encryption key must be valid base64 and decode to exactly 32 bytes",
    ) as exc:
        CredentialKeys(active="a", keys={"a": SecretStr(value)})
    assert value not in str(exc.value)


@pytest.mark.parametrize("action", ["logout", "expiry", "admin", "reuse"])
def test_cleanup_paths(session: Session, action: str) -> None:
    uid, pair, access = _issue(session)
    assert session.get(ProviderCredential, access.session_id) is None
    if action == "reuse":
        assert refresh_local(session, CONFIG, pair.refresh_token, at=NOW, enabled=True)
    row = session.get(LoginSession, access.session_id)
    row.provider = PROVIDER
    session.add(seal_credential(KEYS, row, TOKEN))
    session.flush()
    if action == "logout":
        logout(session, access, at=NOW)
    elif action == "expiry":
        expire_credentials(session, at=NOW)
        assert session.get(ProviderCredential, row.id) is not None
        expire_credentials(session, at=row.expires_at)
    elif action == "admin":
        admin, _, _ = _issue(session)
        group = session.exec(select(Group)).one()
        session.add(
            GroupMembership(user_id=admin, group_id=group.id, source=Source.local)
        )
        revoke_user_sessions(
            session, admin, uid, "lost", at=NOW, key="key", retention=timedelta(days=1)
        )
    else:
        assert (
            refresh_local(session, CONFIG, pair.refresh_token, at=NOW, enabled=True)
            is None
        )
    assert session.exec(select(ProviderCredential)).first() is None
