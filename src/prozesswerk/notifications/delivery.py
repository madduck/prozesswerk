"""Send each pending webhook outbox row once, signed as Standard Webhooks (ADR-0093)."""

import hmac
import json
import logging
import random
from base64 import b64decode, b64encode
from collections.abc import Callable
from datetime import datetime
from hashlib import sha256
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

import httpx2
from sqlalchemy import Engine
from sqlmodel import Session

from ..auth.credentials import CredentialKeys
from ..db.notifications import Notification, WebhookBinding
from ..db.runs import Event
from ..queue.jobs import enqueue_delivery
from .bindings import SECRET_PREFIX, UnreadableBinding, open_secret
from .retries import is_retryable, retry_wait
from .targets import Resolver, Unresolvable, UnsafeTarget, public_addresses

TIMEOUT_SECONDS = 10.0
logger = logging.getLogger(__name__)


class DeliveryFailed(Exception):
    """One attempt failed. The outbox row records the error class first."""

    def __init__(self, error_class: str) -> None:
        super().__init__(error_class)
        self.error_class = error_class


def sign(secret: str, delivery_id: str, timestamp: int, body: bytes) -> str:
    """Return the `webhook-signature` value: `v1,` and the base64 HMAC-SHA256."""
    key = b64decode(secret.removeprefix(SECRET_PREFIX))
    mac = hmac.new(key, f"{delivery_id}.{timestamp}.".encode() + body, sha256)
    return "v1," + b64encode(mac.digest()).decode()


def envelope(process: str, webhook: str, event: Event) -> bytes:
    """Return the CloudEvents 1.0 JSON body for one run event, with its payload."""
    document = {
        "specversion": "1.0",
        "id": f"{event.run_id}:{event.seq}",
        "source": "urn:prozesswerk:engine",
        "type": f"prozesswerk.{event.type}",
        "subject": str(event.run_id),
        "time": event.recorded_at.isoformat(),
        "datacontenttype": "application/json",
        "process": process,
        "webhook": webhook,
        "seq": event.seq,
        "data": event.payload,
    }
    return json.dumps(document, separators=(",", ":"), sort_keys=True).encode()


def _pinned(url: str, address: str) -> str:
    """Name the checked address, so the connection cannot resolve elsewhere."""
    parts = urlsplit(url)
    host = f"[{address}]" if ":" in address else address
    netloc = host if parts.port is None else f"{host}:{parts.port}"
    return urlunsplit(("https", netloc, parts.path or "/", parts.query, ""))


def _post(
    url: str,
    resolve: Resolver,
    transport: httpx2.BaseTransport | None,
    headers: dict[str, str],
    body: bytes,
) -> int:
    """Post to the first public address of the host, keeping the name for TLS.

    Raises:
        UnsafeTarget: The host does not resolve only to public addresses.
    """
    parts = urlsplit(url)
    host = parts.hostname or ""
    address = public_addresses(host, resolve)[0]
    with httpx2.Client(
        transport=transport,
        timeout=TIMEOUT_SECONDS,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        response = client.post(
            _pinned(url, address),
            content=body,
            headers={**headers, "Host": parts.netloc},
            extensions={"sni_hostname": host},
        )
    return response.status_code


def deliver(
    engine: Engine,
    keys: CredentialKeys,
    transport: httpx2.BaseTransport | None,
    resolve: Resolver,
    clock: Callable[[], datetime],
    notification_id: UUID,
    unit: Callable[[], float] = random.random,
) -> None:
    """Make one attempt for a pending outbox row, and record its outcome.

    A transient failure queues the next attempt in the same transaction that
    records it, after the wait of ADR-0021 (ADR-0094). The row stays pending
    until the schedule runs out. The database connection is closed before the
    HTTP call. A row that is not pending is left alone, so a repeated job sends
    nothing twice.

    Raises:
        DeliveryFailed: The attempt failed. The row records the error class.
    """
    with Session(engine) as db:
        row = db.get(Notification, notification_id)
        if row is None or row.status != "pending":
            return
        process, webhook = row.process_name, row.webhook_name
        binding = db.get(WebhookBinding, (process, webhook))
        if binding is None:
            row.status = "failed"
            row.reason = "unbound"
            db.commit()
            return
        event = db.get_one(Event, (row.run_id, row.event_seq))
        body = envelope(process, webhook, event)
        url, key_id, sealed = (
            binding.url,
            binding.key_id,
            binding.secret_ciphertext,
        )
    timestamp = int(clock().timestamp())
    delivery_id = str(notification_id)
    try:
        secret = open_secret(keys, process, webhook, key_id, sealed)
        headers = {
            "Content-Type": "application/cloudevents+json",
            "webhook-id": delivery_id,
            "webhook-timestamp": str(timestamp),
            "webhook-signature": sign(secret, delivery_id, timestamp, body),
        }
        status = _post(url, resolve, transport, headers, body)
    except UnreadableBinding as exc:
        logger.error("%s", exc)
        error: str | None = "secret"
    except Unresolvable:
        error = "dns"
    except UnsafeTarget:
        error = "unsafe_target"
    except httpx2.HTTPError:
        error = "transport"
    else:
        error = None if 200 <= status < 300 else f"http_{status}"
    with Session(engine) as db, db.begin():
        row = db.get_one(Notification, notification_id)
        row.attempts += 1
        if error is None:
            row.status = "sent"
            row.sent_at = clock()
        else:
            row.last_error_class = error
            wait = retry_wait(row.attempts, unit()) if is_retryable(error) else None
            if wait is None:
                row.status = "failed"
            else:
                enqueue_delivery(db, notification_id, wait)
    if error is not None:
        raise DeliveryFailed(error)
