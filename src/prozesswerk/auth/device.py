"""Broker CLI device grants without exposing provider credentials."""

from collections.abc import Callable
from datetime import datetime, timedelta
from hashlib import sha256
from math import ceil
from secrets import token_bytes, token_urlsafe

import httpx2
import jwt
from authlib.integrations.base_client.errors import OAuthError  # type: ignore[import-untyped]
from cryptography.exceptions import InvalidTag
from sqlalchemy import delete
from sqlmodel import Session, col

from ..config.session import SessionConfig
from ..db.login import DeviceGrant
from .provider import DeviceAuthorization, FederatedLogin
from .sessions import Tokens, issue_oidc


def _binding(login: FederatedLogin, digest: bytes) -> bytes:
    settings = login.config.provider
    return (
        b"device-v1:"
        + digest
        + settings.issuer.encode()
        + b"\0"
        + settings.client_id.encode()
    )


def start(
    db: Session,
    login: FederatedLogin,
    authorization: DeviceAuthorization,
    *,
    at: datetime,
) -> str:
    """Store the encrypted grant under a digest of a random engine ticket."""
    ticket = token_urlsafe(32)
    digest = sha256(ticket.encode()).digest()
    keys = login.config.keys
    nonce = token_bytes(12)
    ciphertext = keys.cipher(keys.active).encrypt(
        nonce,
        authorization.device_code.get_secret_value().encode(),
        _binding(login, digest),
    )
    db.execute(delete(DeviceGrant).where(col(DeviceGrant.expires_at) <= at))
    db.add(
        DeviceGrant(
            digest=digest,
            ciphertext=nonce + ciphertext,
            key_id=keys.active,
            interval=authorization.interval,
            next_poll=at + timedelta(seconds=authorization.interval),
            expires_at=at + timedelta(seconds=authorization.expires_in),
        )
    )
    return ticket


def poll(
    db: Session,
    login: FederatedLogin,
    sessions: SessionConfig,
    ticket: str,
    *,
    clock: Callable[[], datetime],
) -> Tokens | int | None:
    """Serialise polls. Return tokens, a delay in seconds or permanent refusal."""
    at = clock()
    grant = db.get(DeviceGrant, sha256(ticket.encode()).digest(), with_for_update=True)
    if grant is None:
        return None
    if grant.expires_at <= at:
        db.delete(grant)
        return None
    if grant.next_poll > at:
        return ceil((grant.next_poll - at).total_seconds())
    keys = login.config.keys
    try:
        data = grant.ciphertext
        code = (
            keys.cipher(grant.key_id)
            .decrypt(data[:12], data[12:], _binding(login, grant.digest))
            .decode()
        )
        tokens = login.provider.poll_device(code)
        # Read the clock after the exchange: the IdP stamps iat during it.
        claims = login.ids.device(tokens.id_token.get_secret_value(), at=clock())
        with db.begin_nested():
            pair = issue_oidc(
                db,
                sessions,
                login.config.groups,
                keys,
                claims,
                tokens.refresh_token.get_secret_value(),
                at=at,
            )
    except OAuthError as error:
        if error.error in ("authorization_pending", "slow_down"):
            if error.error == "slow_down":
                grant.interval += 5
            grant.next_poll = at + timedelta(seconds=grant.interval)
            return grant.interval
        pair = None
    except (
        InvalidTag,
        KeyError,
        ValueError,
        PermissionError,
        httpx2.HTTPError,
        jwt.PyJWTError,
    ):
        pair = None
    db.delete(grant)
    return pair
