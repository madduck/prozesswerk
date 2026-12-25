"""The webhooks of a deployment and their sealed secrets (ADR-0112)."""

from base64 import b64encode
from collections.abc import Collection
from datetime import datetime
from secrets import token_bytes
from urllib.parse import urlsplit
from uuid import UUID

from cryptography.exceptions import InvalidTag
from sqlalchemy import ColumnElement, exists, func, or_, tuple_
from sqlalchemy.orm import aliased
from sqlmodel import Session, col, select

from ..api.schemas import (
    WebhookBearer,
    WebhookChange,
    WebhookDeclaration,
    WebhookDeclarationList,
    WebhookList,
    WebhookParameter,
    WebhookView,
)
from ..auth.administration import require_definition_editor
from ..auth.credentials import CredentialKeys
from ..auth.sessions import RequestConflict
from ..db.audit import SystemEvent, SystemEventType
from ..db.definitions import Definition, DefinitionDeclaredWebhook
from ..db.notifications import Webhook, WebhookValue
from ..db.runs import Run
from .targets import Resolver, public_addresses

SECRET_PREFIX = "whsec_"
_FIELDS = {"bearer": "bearer", "header": "headers", "query": "query"}


class UnreadableSecret(Exception):
    """A sealed value cannot be opened, so it must be set again."""

    def __init__(self, webhook: str, kind: str, name: str) -> None:
        super().__init__(
            f"Webhook {webhook} has a secret that the secrets ring cannot open: "
            f"{kind} {name}".rstrip()
            + ". Set it again. To replace a signing secret, delete the webhook and "
            "create it again."
        )


class SecretRequired(Exception):
    """A request keeps a secret that is not stored, or that a new origin removes."""


class UnknownProcess(Exception):
    """A restriction names a definition that does not exist."""


def new_secret() -> str:
    """Return a Standard Webhooks signing secret: a prefix and 32 random bytes."""
    return SECRET_PREFIX + b64encode(token_bytes(32)).decode()


def _context(webhook: str, kind: str, name: str) -> bytes:
    """Bind a sealed value to its webhook and field."""
    return b"\x00".join(
        part.encode() for part in ("webhook-value-v1", webhook, kind, name)
    )


def seal(
    keys: CredentialKeys, webhook: str, kind: str, name: str, secret: str
) -> tuple[str, bytes]:
    """Encrypt a value under the active key, returning the key id and sealed bytes."""
    nonce = token_bytes(12)
    sealed = keys.cipher(keys.active).encrypt(
        nonce, secret.encode(), _context(webhook, kind, name)
    )
    return keys.active, nonce + sealed


def open_value(keys: CredentialKeys, row: WebhookValue) -> str:
    """Return a stored value, decrypting it if it is sealed.

    Raises:
        UnreadableSecret: The key ID is not in the ring, or the bytes, the webhook
            or the field differ.
    """
    if row.value is not None:
        return row.value
    assert row.key_id is not None and row.ciphertext is not None
    try:
        return (
            keys.cipher(row.key_id)
            .decrypt(
                row.ciphertext[:12],
                row.ciphertext[12:],
                _context(row.webhook_name, row.kind, row.name),
            )
            .decode()
        )
    except (KeyError, InvalidTag) as exc:
        raise UnreadableSecret(row.webhook_name, row.kind, row.name) from exc


def _is_latest() -> ColumnElement[bool]:
    newer = aliased(Definition)
    latest = select(func.max(newer.version)).where(newer.name == Definition.name)
    return col(Definition.version) == latest.scalar_subquery()


def _views(db: Session, webhooks: Collection[Webhook]) -> list[WebhookView]:
    """Describe webhooks without their secret values.

    A definition uses a webhook if its latest version names it, or a version with
    a running run does.
    """
    names = [webhook.name for webhook in webhooks]
    bearers = set()
    parameters: dict[tuple[str, str], list[WebhookParameter]] = {}
    for row in db.exec(
        select(WebhookValue)
        .where(col(WebhookValue.webhook_name).in_(names))
        .order_by(col(WebhookValue.name))
    ):
        if row.kind == "bearer":
            bearers.add(row.webhook_name)
        elif row.kind != "signing":
            parameters.setdefault((row.webhook_name, row.kind), []).append(
                WebhookParameter(
                    name=row.name, value=row.value, secret=row.value is None
                )
            )
    running = exists().where(
        col(Run.definition_id) == col(Definition.id), col(Run.status) == "running"
    )
    users: dict[str, list[str]] = {}
    for name, process in db.exec(
        select(DefinitionDeclaredWebhook.name, Definition.name)
        .join(Definition)
        .where(
            col(DefinitionDeclaredWebhook.name).in_(names), or_(_is_latest(), running)
        )
        .distinct()
        .order_by(col(Definition.name))
    ):
        users.setdefault(name, []).append(process)
    return [
        WebhookView(
            name=webhook.name,
            description=webhook.description,
            url=webhook.url,
            process=webhook.process_name,
            bearer=WebhookBearer() if webhook.name in bearers else None,
            headers=parameters.get((webhook.name, "header"), []),
            query=parameters.get((webhook.name, "query"), []),
            used_by=users.get(webhook.name, []),
        )
        for webhook in webhooks
    ]


def _origin(url: str) -> tuple[str | None, int]:
    parts = urlsplit(url)
    return parts.hostname, parts.port or 443


def _host(url: str) -> str:
    """Name the host and port only. The rest of a URL can contain a token."""
    return urlsplit(url).netloc


def _set_values(
    db: Session,
    webhook: Webhook,
    change: WebhookChange,
    keys: CredentialKeys,
    moved: bool,
) -> set[str]:
    """Make the stored values match the request, and name the fields that changed.

    A secret without a value keeps the stored one, unless the webhook moved to
    another origin: its new receiver must not get a secret meant for the old one.

    Raises:
        SecretRequired: There is no stored secret to keep, or it may not be kept.
    """
    stored = {
        (row.kind, row.name): row
        for row in db.exec(
            select(WebhookValue).where(
                WebhookValue.webhook_name == webhook.name,
                WebhookValue.kind != "signing",
            )
        )
    }
    wanted = {
        (kind, item.name): (item.value, item.secret)
        for kind, items in (("header", change.headers), ("query", change.query))
        for item in items
    }
    if change.bearer is not None:
        wanted["bearer", ""] = (change.bearer.value, True)
    changed = set()
    for key, row in stored.items():
        if key not in wanted:
            db.delete(row)
            changed.add(_FIELDS[key[0]])
    for (kind, name), (value, secret) in wanted.items():
        current = stored.get((kind, name))
        if value is None:
            if moved or current is None or current.ciphertext is None:
                raise SecretRequired(name or kind)
            continue
        if current is not None and not secret and current.value == value:
            continue
        row = current or WebhookValue(webhook_name=webhook.name, kind=kind, name=name)
        row.value, row.key_id, row.ciphertext = value, None, None
        if secret:
            row.value = None
            row.key_id, row.ciphertext = seal(keys, webhook.name, kind, name, value)
        db.add(row)
        changed.add(_FIELDS[kind])
    return changed


def save(
    db: Session,
    actor: UUID,
    name: str,
    change: WebhookChange,
    create: bool,
    keys: CredentialKeys,
    resolve: Resolver,
    at: datetime,
) -> tuple[WebhookView, str | None]:
    """Create a webhook with a new signing secret, or replace an existing one.

    The host must resolve to public addresses only, now and at delivery (T-21).
    The signing secret is returned only on creation.

    Raises:
        PermissionError: The actor is not a designer or administrator.
        RequestConflict: The webhook to create exists.
        LookupError: The webhook to change does not exist.
        UnknownProcess: The restriction names no deployed definition.
        UnsafeTarget: The host does not resolve to public addresses.
        SecretRequired: The request keeps a secret that it must set again.
    """
    require_definition_editor(db, actor)
    if (
        change.process is not None
        and db.exec(
            select(Definition.id).where(Definition.name == change.process)
        ).first()
        is None
    ):
        raise UnknownProcess(change.process)
    public_addresses(urlsplit(change.url).hostname or "", resolve)
    db.exec(select(func.pg_advisory_xact_lock(func.hashtext(f"webhook:{name}"))))
    webhook = db.get(Webhook, name)
    if create:
        if webhook is not None:
            raise RequestConflict("webhook_exists")
        webhook = Webhook(
            name=name,
            description=change.description,
            url=change.url,
            process_name=change.process,
            updated_at=at,
        )
        db.add(webhook)
        db.flush()
        secret = new_secret()
        key_id, sealed = seal(keys, name, "signing", "", secret)
        db.add(
            WebhookValue(
                webhook_name=name, kind="signing", key_id=key_id, ciphertext=sealed
            )
        )
        _set_values(db, webhook, change, keys, moved=False)
        _audit(db, actor, at, SystemEventType.WebhookCreated, webhook)
        db.flush()
        return _views(db, [webhook])[0], secret
    if webhook is None:
        raise LookupError(name)
    moved = _origin(webhook.url) != _origin(change.url)
    changed = _set_values(db, webhook, change, keys, moved)
    before = {
        "old_host": _host(webhook.url),
        "old_process": webhook.process_name,
    }
    for field, column in (
        ("description", "description"),
        ("url", "url"),
        ("process", "process_name"),
    ):
        if getattr(webhook, column) != getattr(change, field):
            setattr(webhook, column, getattr(change, field))
            changed.add(field)
    if changed:
        webhook.updated_at = at
        _audit(
            db,
            actor,
            at,
            SystemEventType.WebhookChanged,
            webhook,
            fields=sorted(changed),
            **before,
        )
    db.flush()
    return _views(db, [webhook])[0], None


def _audit(
    db: Session,
    actor: UUID,
    at: datetime,
    event: SystemEventType,
    webhook: Webhook,
    **details: object,
) -> None:
    """Record who changed a webhook, without values or full URLs (ADR-0043)."""
    db.add(
        SystemEvent(
            type=event,
            actor=str(actor),
            occurred_at=at,
            payload={
                "name": webhook.name,
                "host": _host(webhook.url),
                "process": webhook.process_name,
                **details,
            },
        )
    )


def delete(db: Session, actor: UUID, name: str, at: datetime) -> None:
    """Delete a webhook and its secrets. Later events for the name record `unbound`.

    Raises:
        PermissionError: The actor is not a designer or administrator.
        LookupError: The webhook does not exist.
    """
    require_definition_editor(db, actor)
    webhook = db.get(Webhook, name)
    if webhook is None:
        raise LookupError(name)
    _audit(db, actor, at, SystemEventType.WebhookDeleted, webhook)
    db.delete(webhook)


def show(db: Session, actor: UUID, name: str) -> WebhookView:
    """Return one webhook without its secret values.

    Raises:
        PermissionError: The actor is not a designer or administrator.
        LookupError: The webhook does not exist.
    """
    require_definition_editor(db, actor)
    webhook = db.get(Webhook, name)
    if webhook is None:
        raise LookupError(name)
    return _views(db, [webhook])[0]


def page(db: Session, actor: UUID, limit: int, cursor: str | None) -> WebhookList:
    """List webhooks by name. The cursor is the last name of the previous page.

    Raises:
        PermissionError: The actor is not a designer or administrator.
    """
    require_definition_editor(db, actor)
    query = select(Webhook).order_by(col(Webhook.name)).limit(limit + 1)
    if cursor is not None:
        query = query.where(col(Webhook.name) > cursor)
    rows = db.exec(query).all()
    return WebhookList(
        items=_views(db, rows[:limit]),
        next_cursor=rows[limit - 1].name if len(rows) > limit else None,
    )


def declarations(
    db: Session, actor: UUID, limit: int, cursor: str | None
) -> WebhookDeclarationList:
    """List the names that the latest version of each definition declares.

    The cursor is the last `process/name` of the previous page. Webhook names
    contain no `/`, so the cursor splits on the last one, and a process may.

    Raises:
        PermissionError: The actor is not a designer or administrator.
        ValueError: The cursor has no `/`.
    """
    require_definition_editor(db, actor)
    query = (
        select(
            Definition.name,
            DefinitionDeclaredWebhook.name,
            DefinitionDeclaredWebhook.event_types,
            Webhook.name,
        )
        .join(
            DefinitionDeclaredWebhook,
            col(DefinitionDeclaredWebhook.definition_id) == col(Definition.id),
        )
        .outerjoin(
            Webhook,
            (col(Webhook.name) == col(DefinitionDeclaredWebhook.name))
            & (
                col(Webhook.process_name).is_(None)
                | (col(Webhook.process_name) == col(Definition.name))
            ),
        )
        .where(_is_latest())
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
        WebhookDeclaration(
            process=process,
            name=name,
            events=events,
            status="unbound" if webhook is None else "bound",
        )
        for process, name, events, webhook in rows[:limit]
    ]
    return WebhookDeclarationList(
        items=items,
        next_cursor=f"{items[-1].process}/{items[-1].name}"
        if len(rows) > limit
        else None,
    )
