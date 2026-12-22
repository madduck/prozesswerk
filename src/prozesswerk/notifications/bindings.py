"""Deployment webhook bindings and their sealed signing secrets (ADR-0049, ADR-0093)."""

from base64 import b64encode
from dataclasses import dataclass
from datetime import datetime
from secrets import token_bytes
from urllib.parse import urlsplit
from uuid import UUID

from cryptography.exceptions import InvalidTag
from sqlalchemy import func, tuple_
from sqlalchemy.orm import aliased
from sqlmodel import Session, col, select

from ..auth.administration import require_admin
from ..auth.credentials import CredentialKeys
from ..db.definitions import Definition, DefinitionDeclaredWebhook
from ..db.notifications import WebhookBinding
from .targets import Resolver, public_addresses

SECRET_PREFIX = "whsec_"


class UnreadableBinding(Exception):
    """A sealed secret cannot be opened, so the binding must be created again."""

    def __init__(self, process: str, name: str) -> None:
        super().__init__(
            f"Webhook binding {process}/{name} cannot be opened by the secrets ring. "
            "Re-bind it: remove it, then create it again."
        )


@dataclass(frozen=True)
class Binding:
    """A declared webhook of a process, with its URL when it is bound."""

    process: str
    name: str
    events: tuple[str, ...]
    url: str | None
    secret: str | None = None


def new_secret() -> str:
    """Return a Standard Webhooks signing secret: a prefix and 32 random bytes."""
    return SECRET_PREFIX + b64encode(token_bytes(32)).decode()


def _context(process: str, name: str) -> bytes:
    """Bind a sealed secret to its process and webhook name."""
    return b"webhook-secret-v1\x00" + process.encode() + b"\x00" + name.encode()


def seal(
    keys: CredentialKeys, process: str, name: str, secret: str
) -> tuple[str, bytes]:
    """Encrypt a secret under the active key, returning the key id and the sealed bytes."""
    nonce = token_bytes(12)
    sealed = keys.cipher(keys.active).encrypt(
        nonce, secret.encode(), _context(process, name)
    )
    return keys.active, nonce + sealed


def open_secret(
    keys: CredentialKeys, process: str, name: str, key_id: str, sealed: bytes
) -> str:
    """Authenticate and decrypt a stored secret for its binding.

    Raises:
        UnreadableBinding: The key ID is not in the ring, or the bytes or the
            binding differ.
    """
    try:
        return (
            keys.cipher(key_id)
            .decrypt(sealed[:12], sealed[12:], _context(process, name))
            .decode()
        )
    except (KeyError, InvalidTag) as exc:
        raise UnreadableBinding(process, name) from exc


def _latest(db: Session, process: str) -> Definition | None:
    return db.exec(
        select(Definition)
        .where(Definition.name == process)
        .order_by(col(Definition.version).desc())
        .limit(1)
    ).one_or_none()


def bind(
    db: Session,
    actor: UUID,
    process: str,
    name: str,
    url: str,
    keys: CredentialKeys,
    resolve: Resolver,
    at: datetime,
) -> Binding:
    """Create or re-point a binding. A new binding gets a secret, returned once.

    The name must be declared by the process's latest version. The host must
    resolve to public addresses only, now and at delivery (T-21). With the
    development flag on, loopback also counts (ADR-0095).

    Raises:
        PermissionError: The actor is not an administrator.
        LookupError: The process or the declared name does not exist.
        UnsafeTarget: The host does not resolve to public addresses.
    """
    require_admin(db, actor)
    latest = _latest(db, process)
    if latest is None:
        raise LookupError(process)
    events = _declared(db, latest.id).get(name)
    if events is None:
        raise LookupError(name)
    public_addresses(urlsplit(url).hostname or "", resolve)
    db.exec(
        select(func.pg_advisory_xact_lock(func.hashtext(f"webhook:{process}:{name}")))
    )
    binding = db.get(WebhookBinding, (process, name))
    secret = None
    if binding is None:
        secret = new_secret()
        key_id, sealed = seal(keys, process, name, secret)
        db.add(
            WebhookBinding(
                process_name=process,
                webhook_name=name,
                url=url,
                secret_ciphertext=sealed,
                key_id=key_id,
                updated_at=at,
            )
        )
    else:
        binding.url = url
        binding.updated_at = at
    return Binding(process, name, events, url, secret)


def _declared(db: Session, definition_id: UUID) -> dict[str, tuple[str, ...]]:
    return {
        row.name: tuple(row.event_types)
        for row in db.exec(
            select(DefinitionDeclaredWebhook).where(
                DefinitionDeclaredWebhook.definition_id == definition_id
            )
        )
    }


def unbind(db: Session, actor: UUID, process: str, name: str) -> None:
    """Remove a binding. Later events for the name record `unbound`.

    Raises:
        PermissionError: The actor is not an administrator.
        LookupError: The binding does not exist.
    """
    require_admin(db, actor)
    binding = db.get(WebhookBinding, (process, name))
    if binding is None:
        raise LookupError(name)
    db.delete(binding)


def bindings(
    db: Session, actor: UUID, limit: int, cursor: str | None
) -> tuple[list[Binding], str | None]:
    """List one page of declared names of every process's latest version.

    The cursor is the last `process/name` of the previous page. Webhook names
    contain no `/`, so the cursor splits on the last one, and a process may.

    Raises:
        PermissionError: The actor is not an administrator.
        ValueError: The cursor has no `/`.
    """
    require_admin(db, actor)
    newer = aliased(Definition)
    latest = (
        select(func.max(newer.version))
        .where(newer.name == Definition.name)
        .scalar_subquery()
    )
    query = (
        select(
            Definition.name,
            DefinitionDeclaredWebhook.name,
            DefinitionDeclaredWebhook.event_types,
            WebhookBinding.url,
        )
        .join(
            DefinitionDeclaredWebhook,
            col(DefinitionDeclaredWebhook.definition_id) == col(Definition.id),
        )
        .outerjoin(
            WebhookBinding,
            (col(WebhookBinding.process_name) == col(Definition.name))
            & (col(WebhookBinding.webhook_name) == col(DefinitionDeclaredWebhook.name)),
        )
        .where(col(Definition.version) == latest)
    )
    if cursor is not None:
        process, sep, name = cursor.rpartition("/")
        if not sep:
            raise ValueError("invalid_cursor")
        query = query.where(
            tuple_(Definition.name, DefinitionDeclaredWebhook.name) > (process, name)
        )
    rows = db.exec(
        query.order_by(col(Definition.name), col(DefinitionDeclaredWebhook.name)).limit(
            limit + 1
        )
    ).all()
    items = [
        Binding(process, name, tuple(events), url)
        for process, name, events, url in rows[:limit]
    ]
    following = f"{items[-1].process}/{items[-1].name}" if len(rows) > limit else None
    return items, following
