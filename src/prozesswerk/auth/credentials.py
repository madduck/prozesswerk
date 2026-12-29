"""Authenticated encryption for server-only provider credentials."""

from base64 import b64decode
from datetime import datetime
from gettext import gettext as _
from secrets import token_bytes
from typing import Self

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel, ConfigDict, SecretStr, model_validator
from sqlalchemy import delete
from sqlmodel import Session, col, select

from ..db.sessions import LoginSession, ProviderCredential


class CredentialKeys(BaseModel):
    """Write with the active key and keep older keys for reads during rotation."""

    model_config = ConfigDict(hide_input_in_errors=True)
    active: str = ""
    keys: dict[str, SecretStr]

    @model_validator(mode="after")
    def validate_keys(self) -> Self:
        """Require base64-encoded AES-256 keys, and a name if there are several."""
        if not self.active and len(self.keys) == 1:
            (self.active,) = self.keys
        if self.active not in self.keys:
            raise ValueError("missing_active_key")
        for key in self.keys.values():
            try:
                valid = len(b64decode(key.get_secret_value(), validate=True)) == 32
            except ValueError:
                valid = False
            if not valid:
                raise ValueError(
                    _(
                        "Each encryption key must be valid base64 and decode to exactly 32 bytes."
                    )
                )
        return self

    def cipher(self, key_id: str) -> AESGCM:
        """Select the authenticated cipher for a stored key ID."""
        return AESGCM(b64decode(self.keys[key_id].get_secret_value(), validate=True))


def _binding(row: LoginSession) -> bytes:
    return (
        b"provider-refresh-v1:"
        + row.id.bytes
        + row.user_id.bytes
        + row.provider.encode()
    )


def seal_credential(
    keys: CredentialKeys, row: LoginSession, token: str
) -> ProviderCredential:
    """Encrypt a provider token with a fresh nonce and session-bound metadata."""
    nonce = token_bytes(12)
    ciphertext = keys.cipher(keys.active).encrypt(nonce, token.encode(), _binding(row))
    return ProviderCredential(
        session_id=row.id, key_id=keys.active, ciphertext=nonce + ciphertext
    )


def open_credential(
    keys: CredentialKeys, row: LoginSession, credential: ProviderCredential
) -> str:
    """Authenticate the ciphertext against the login before releasing the token."""
    data = credential.ciphertext
    return (
        keys.cipher(credential.key_id)
        .decrypt(data[:12], data[12:], _binding(row))
        .decode()
    )


def expire_credentials(db: Session, *, at: datetime) -> None:
    """Delete provider secrets for expired sessions without deleting audit data."""
    expired = select(LoginSession.id).where(LoginSession.expires_at <= at)
    db.execute(
        delete(ProviderCredential).where(
            col(ProviderCredential.session_id).in_(expired)
        )
    )
