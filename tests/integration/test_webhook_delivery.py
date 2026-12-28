"""Deliver outbox rows to bound endpoints, through the queue (ADR-0093, ADR-0023)."""

import asyncio
import json
import logging
import os
import socket
from base64 import b64encode
from collections.abc import Callable
from datetime import datetime
from functools import partial
from uuid import UUID

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlmodel import Session, select

from prozesswerk.api.server import create_server
from prozesswerk.auth.credentials import CredentialKeys
from prozesswerk.config.dev import ALLOW_HTTP_LOCALHOST
from prozesswerk.db.notifications import Notification, Webhook, WebhookValue
from prozesswerk.notifications.delivery import DeliveryFailed, deliver, sign
from prozesswerk.notifications.registry import seal
from prozesswerk.notifications.targets import Resolver
from prozesswerk.processes.execution import start
from prozesswerk.queue.worker import serve

from .test_api import NOW
from .test_provider_credentials import KEYS
from .test_webhook_outbox import _AT, _deploy, _register

_SECRET = "whsec_test"
_PUBLIC = "93.184.216.34"
_HOOK = "https://example.org/hooks/finance"


def _resolver(answers: dict[str, list[str]]) -> Resolver:
    """Answer from a table, so a test can change an answer between two steps."""

    def resolve(host: str) -> list[str]:
        return answers[host]

    return resolve


def _clock() -> datetime:
    return NOW


def _queue_row(engine: Engine, url: str = _HOOK) -> UUID:
    """Create the draft's webhook, start a run, and return its outbox row ID."""
    _register(engine, url)
    access, definition_id = _deploy(engine)
    with Session(engine) as db, db.begin():
        start(db, definition_id, access, _AT)
    with Session(engine) as db:
        return db.exec(select(Notification.id)).one()


def _row(engine: Engine, row_id: UUID) -> Notification:
    with Session(engine) as db:
        row = db.get_one(Notification, row_id)
        db.expunge(row)
        return row


def _middle() -> float:
    """Draw the middle of the jitter range, so each wait is the schedule exactly."""
    return 0.5


def _job_waits(engine: Engine, row_id: UUID) -> list[float]:
    """Return the seconds until each queued job of a row is due, oldest first."""
    query = text(
        "SELECT EXTRACT(EPOCH FROM execute_after - NOW()) FROM pgqueuer "
        "WHERE entrypoint = 'webhook_delivery' AND payload = :payload ORDER BY id"
    )
    with Session(engine) as db:
        waits = db.execute(query, {"payload": str(row_id).encode()}).scalars().all()
    return [float(wait) for wait in waits]


def _transport(
    seen: list[httpx2.Request], status: int = 204, error: bool = False
) -> httpx2.MockTransport:
    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        if error:
            raise httpx2.ConnectError("refused", request=request)
        return httpx2.Response(status)

    return httpx2.MockTransport(handle)


@pytest.mark.story("US-NTF-03")
def test_signed_cloudevent_is_posted_to_the_checked_address(
    app_database: Engine,
) -> None:
    row_id = _queue_row(app_database)
    seen: list[httpx2.Request] = []
    resolve = _resolver({"example.org": [_PUBLIC]})
    deliver(app_database, KEYS, _transport(seen), resolve, _clock, row_id)
    (request,) = seen
    assert request.method == "POST"
    assert request.url.host == _PUBLIC
    assert request.url.path == "/hooks/finance"
    assert request.headers["host"] == "example.org"
    assert request.extensions["sni_hostname"] == "example.org"
    assert request.headers["content-type"] == "application/cloudevents+json"
    timestamp = int(NOW.timestamp())
    assert request.headers["webhook-id"] == str(row_id)
    assert request.headers["webhook-timestamp"] == str(timestamp)
    expected = sign(_SECRET, str(row_id), timestamp, request.content)
    assert request.headers["webhook-signature"] == expected
    body = json.loads(request.content)
    assert body["type"] == "prozesswerk.RunStarted"
    assert body["process"] == "Draft" and body["webhook"] == "finance"
    assert body["seq"] == 1 and body["data"]["schema_version"] == 1
    row = _row(app_database, row_id)
    assert (row.status, row.attempts, row.sent_at) == ("sent", 1, NOW)
    assert row.last_error_class is None
    deliver(app_database, KEYS, _transport(seen), resolve, _clock, row_id)
    assert len(seen) == 1


@pytest.mark.story("US-NTF-02")
def test_token_headers_and_query_are_sent_but_not_logged(
    app_database: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    row_id = _queue_row(app_database, f"{_HOOK}?fixed=1")
    with Session(app_database) as db, db.begin():
        for kind, name, secret in [
            ("bearer", "", "token"),
            ("header", "x-key", "key"),
            ("query", "code", "a b&c"),
        ]:
            key_id, sealed = seal(KEYS, "finance", kind, name, secret)
            db.add(
                WebhookValue(
                    webhook_name="finance",
                    kind=kind,
                    name=name,
                    key_id=key_id,
                    ciphertext=sealed,
                )
            )
        for kind, name in [("header", "x-team"), ("query", "team")]:
            db.add(
                WebhookValue(
                    webhook_name="finance", kind=kind, name=name, value="books"
                )
            )
    seen: list[httpx2.Request] = []
    resolve = _resolver({"example.org": [_PUBLIC]})
    deliver(app_database, KEYS, _transport(seen), resolve, _clock, row_id)
    (request,) = seen
    assert request.headers["authorization"] == "Bearer token"
    assert request.headers["x-key"] == "key"
    assert request.headers["x-team"] == "books"
    assert sorted(request.url.params.multi_items()) == [
        ("code", "a b&c"),
        ("fixed", "1"),
        ("team", "books"),
    ]
    assert request.headers["webhook-signature"] == sign(
        _SECRET, str(row_id), int(NOW.timestamp()), request.content
    )
    assert "hooks/finance" not in caplog.text


@pytest.mark.story("US-NTF-03")
def test_address_that_turns_private_is_refused_at_delivery(
    app_database: Engine,
) -> None:
    row_id = _queue_row(app_database)
    answers = {"example.org": ["10.0.0.5"]}
    seen: list[httpx2.Request] = []
    with pytest.raises(DeliveryFailed) as failure:
        deliver(
            app_database,
            KEYS,
            _transport(seen),
            _resolver(answers),
            _clock,
            row_id,
        )
    assert failure.value.error_class == "unsafe_target"
    assert seen == []
    row = _row(app_database, row_id)
    assert (row.status, row.attempts, row.last_error_class) == (
        "failed",
        1,
        "unsafe_target",
    )


def _failing(error: Exception) -> Resolver:
    """Fail every lookup with the error, as the system resolver does."""

    def resolve(host: str) -> list[str]:
        raise error

    return resolve


@pytest.mark.story("US-NTF-03")
@pytest.mark.parametrize(
    "answers",
    [{"example.org": ["10.0.0.5"]}, {"example.org": [_PUBLIC, "10.0.0.5"]}],
)
def test_refused_address_is_terminal_and_not_retried(
    app_database: Engine, answers: dict[str, list[str]]
) -> None:
    row_id = _queue_row(app_database)
    seen: list[httpx2.Request] = []
    with pytest.raises(DeliveryFailed) as failure:
        deliver(
            app_database,
            KEYS,
            _transport(seen),
            _resolver(answers),
            _clock,
            row_id,
            _middle,
        )
    assert failure.value.error_class == "unsafe_target"
    assert seen == []
    row = _row(app_database, row_id)
    assert (row.status, row.attempts, row.last_error_class) == (
        "failed",
        1,
        "unsafe_target",
    )
    # Only the job that the event queued. A retry would add a second one.
    assert len(_job_waits(app_database, row_id)) == 1


@pytest.mark.parametrize(
    "error",
    [
        socket.gaierror(socket.EAI_NONAME, "name not known"),
        socket.gaierror(socket.EAI_AGAIN, "temporary failure"),
        TimeoutError("lookup timed out"),
    ],
)
def test_failed_lookup_is_recorded_and_retried_after_a_minute(
    app_database: Engine, error: OSError
) -> None:
    row_id = _queue_row(app_database)
    seen: list[httpx2.Request] = []
    with pytest.raises(DeliveryFailed) as failure:
        deliver(
            app_database,
            KEYS,
            _transport(seen),
            _failing(error),
            _clock,
            row_id,
            _middle,
        )
    assert failure.value.error_class == "dns"
    assert seen == []
    row = _row(app_database, row_id)
    assert (row.status, row.attempts, row.last_error_class) == ("pending", 1, "dns")
    (_, retry) = _job_waits(app_database, row_id)
    assert retry == pytest.approx(60, abs=1)


@pytest.mark.parametrize(
    ("transport", "error_class"),
    [
        (lambda seen: _transport(seen, status=500), "http_500"),
        (lambda seen: _transport(seen, error=True), "transport"),
    ],
)
def test_transient_failure_is_recorded_and_retried_after_a_minute(
    app_database: Engine,
    transport: Callable[[list[httpx2.Request]], httpx2.MockTransport],
    error_class: str,
) -> None:
    row_id = _queue_row(app_database)
    seen: list[httpx2.Request] = []
    resolve = _resolver({"example.org": [_PUBLIC]})
    with pytest.raises(DeliveryFailed) as failure:
        deliver(app_database, KEYS, transport(seen), resolve, _clock, row_id, _middle)
    assert failure.value.error_class == error_class
    assert len(seen) == 1
    row = _row(app_database, row_id)
    assert (row.status, row.attempts, row.last_error_class) == (
        "pending",
        1,
        error_class,
    )
    # The first job is the one the event queued. The second is the retry.
    (_, retry) = _job_waits(app_database, row_id)
    assert retry == pytest.approx(60, abs=1)


def test_retried_delivery_is_sent_on_a_later_attempt(app_database: Engine) -> None:
    row_id = _queue_row(app_database)
    resolve = _resolver({"example.org": [_PUBLIC]})
    with pytest.raises(DeliveryFailed):
        deliver(
            app_database,
            KEYS,
            _transport([], status=503),
            resolve,
            _clock,
            row_id,
            _middle,
        )
    seen: list[httpx2.Request] = []
    deliver(app_database, KEYS, _transport(seen), resolve, _clock, row_id, _middle)
    assert len(seen) == 1
    row = _row(app_database, row_id)
    assert (row.status, row.attempts, row.sent_at) == ("sent", 2, NOW)


def test_delivery_fails_for_good_when_the_attempts_are_spent(
    app_database: Engine,
) -> None:
    row_id = _queue_row(app_database)
    resolve = _resolver({"example.org": [_PUBLIC]})
    for _ in range(4):
        with pytest.raises(DeliveryFailed):
            deliver(
                app_database,
                KEYS,
                _transport([], status=503),
                resolve,
                _clock,
                row_id,
                _middle,
            )
    row = _row(app_database, row_id)
    assert (row.status, row.attempts, row.last_error_class) == (
        "failed",
        4,
        "http_503",
    )
    # The event's job, then the retries after one, five and thirty minutes.
    (_, *retries) = _job_waits(app_database, row_id)
    assert retries == [
        pytest.approx(60, abs=1),
        pytest.approx(300, abs=1),
        pytest.approx(1800, abs=1),
    ]


@pytest.mark.parametrize("status", [302, 404])
def test_terminal_status_fails_at_once_without_a_retry(
    app_database: Engine, status: int
) -> None:
    row_id = _queue_row(app_database)
    resolve = _resolver({"example.org": [_PUBLIC]})
    with pytest.raises(DeliveryFailed) as failure:
        deliver(
            app_database,
            KEYS,
            _transport([], status=status),
            resolve,
            _clock,
            row_id,
            _middle,
        )
    assert failure.value.error_class == f"http_{status}"
    row = _row(app_database, row_id)
    assert (row.status, row.attempts, row.last_error_class) == (
        "failed",
        1,
        f"http_{status}",
    )
    assert len(_job_waits(app_database, row_id)) == 1


def test_unreadable_secret_is_recorded_as_a_failure(app_database: Engine) -> None:
    row_id = _queue_row(app_database)
    with Session(app_database) as db, db.begin():
        row = db.get_one(WebhookValue, ("finance", "signing", ""))
        assert row.ciphertext is not None
        row.ciphertext = row.ciphertext[:-1] + bytes([row.ciphertext[-1] ^ 1])
    seen: list[httpx2.Request] = []
    resolve = _resolver({"example.org": [_PUBLIC]})
    with pytest.raises(DeliveryFailed) as failure:
        deliver(app_database, KEYS, _transport(seen), resolve, _clock, row_id)
    assert failure.value.error_class == "secret"
    assert seen == []


@pytest.mark.parametrize("change", ["deleted", "restricted"])
def test_webhook_that_became_unusable_records_unbound_without_sending(
    app_database: Engine, change: str
) -> None:
    row_id = _queue_row(app_database)
    with Session(app_database) as db, db.begin():
        webhook = db.get_one(Webhook, "finance")
        if change == "deleted":
            db.delete(webhook)
        else:
            webhook.process_name = "Other"
    seen: list[httpx2.Request] = []
    resolve = _resolver({"example.org": [_PUBLIC]})
    deliver(app_database, KEYS, _transport(seen), resolve, _clock, row_id)
    assert seen == []
    row = _row(app_database, row_id)
    assert (row.status, row.reason) == ("failed", "unbound")


def test_ip_literal_with_port_keeps_both_in_the_request(app_database: Engine) -> None:
    address = "2606:2800:220:1:248:1893:25c8:1946"
    row_id = _queue_row(app_database, f"https://[{address}]:8443/hooks/finance")
    seen: list[httpx2.Request] = []
    resolve = _resolver({})
    deliver(app_database, KEYS, _transport(seen), resolve, _clock, row_id)
    (request,) = seen
    assert request.url.host == address
    assert request.url.port == 8443
    assert request.headers["host"] == f"[{address}]:8443"


@pytest.mark.story("US-NTF-03")
def test_dev_flag_posts_over_https_to_the_checked_loopback_address(
    app_database: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ALLOW_HTTP_LOCALHOST, "1")
    row_id = _queue_row(app_database, "https://localhost:8443/hooks/finance")
    seen: list[httpx2.Request] = []
    resolve = _resolver({"localhost": ["127.0.0.1"]})
    deliver(app_database, KEYS, _transport(seen), resolve, _clock, row_id)
    (request,) = seen
    assert request.url.scheme == "https"
    assert request.url.host == "127.0.0.1"
    assert request.url.port == 8443
    assert request.headers["host"] == "localhost:8443"
    assert request.extensions["sni_hostname"] == "localhost"


@pytest.mark.story("US-NTF-03")
def test_loopback_target_is_refused_without_the_dev_flag(
    app_database: Engine,
) -> None:
    row_id = _queue_row(app_database, "https://localhost:8443/hooks/finance")
    seen: list[httpx2.Request] = []
    resolve = _resolver({"localhost": ["127.0.0.1"]})
    with pytest.raises(DeliveryFailed) as failure:
        deliver(app_database, KEYS, _transport(seen), resolve, _clock, row_id)
    assert failure.value.error_class == "unsafe_target"
    assert seen == []


def test_consumer_delivers_queued_events(app_database: Engine) -> None:
    row_id = _queue_row(app_database)
    url = app_database.url.set(drivername="postgresql").render_as_string(
        hide_password=False
    )
    seen: list[httpx2.Request] = []
    deliver_one = partial(
        deliver,
        app_database,
        KEYS,
        _transport(seen),
        _resolver({"example.org": [_PUBLIC]}),
        _clock,
    )

    async def exercise() -> None:
        stop = asyncio.Event()
        consumer = asyncio.create_task(serve(url, deliver_one, stop))
        for _ in range(100):
            await asyncio.sleep(0.1)
            if _row(app_database, row_id).status != "pending":
                break
        stop.set()
        await consumer

    asyncio.run(exercise())
    assert _row(app_database, row_id).status == "sent"
    assert len(seen) == 1


@pytest.mark.story("US-NTF-03")
def test_consumer_logs_a_rejected_delivery_without_a_traceback(
    app_database: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    row_id = _queue_row(app_database)
    url = app_database.url.set(drivername="postgresql").render_as_string(
        hide_password=False
    )
    deliver_one = partial(
        deliver,
        app_database,
        KEYS,
        _transport([], status=401),
        _resolver({"example.org": [_PUBLIC]}),
        _clock,
    )

    async def exercise() -> None:
        stop = asyncio.Event()
        consumer = asyncio.create_task(serve(url, deliver_one, stop))
        for _ in range(100):
            await asyncio.sleep(0.1)
            if _row(app_database, row_id).status != "pending":
                break
        stop.set()
        await consumer

    with caplog.at_level(logging.ERROR):
        asyncio.run(exercise())
    assert _row(app_database, row_id).status == "failed"
    errors = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert len(errors) == 1
    assert "HTTP 401" in errors[0].getMessage()
    assert errors[0].exc_info is None
    assert "Traceback" not in caplog.text


@pytest.mark.parametrize("ring", ["none", "federation", "secrets"])
def test_server_starts_webhook_features_only_with_the_secrets_ring(
    app_database: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    ring: str,
) -> None:
    # Ambient ring settings must not decide the case under test.
    for name in [
        name
        for name in os.environ
        if name.startswith(("PROZESSWERK_FEDERATION__", "PROZESSWERK_SECRETS__"))
    ]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("PROZESSWERK_AUTH__LOCAL_ENABLED", "true")
    monkeypatch.setenv("PROZESSWERK_AUTH__LIMITS__PER_USERNAME", "3")
    monkeypatch.setenv("PROZESSWERK_AUTH__LIMITS__PER_IP", "5")
    monkeypatch.setenv("PROZESSWERK_AUTH__LIMITS__WINDOW", "PT1M")
    monkeypatch.setenv("PROZESSWERK_SESSION__SIGNING_KEY", "test-only-" * 4)
    monkeypatch.setenv("PROZESSWERK_SESSION__SESSION_TTL", "P1D")
    key = b64encode(b"a" * 32).decode()
    if ring == "secrets":
        monkeypatch.setenv("PROZESSWERK_SECRETS__ACTIVE", "test")
        monkeypatch.setenv("PROZESSWERK_SECRETS__KEYS", json.dumps({"test": key}))
    if ring == "federation":
        monkeypatch.setenv("PROZESSWERK_FEDERATION__KEYS__ACTIVE", "test")
        monkeypatch.setenv(
            "PROZESSWERK_FEDERATION__KEYS__KEYS", json.dumps({"test": key})
        )
        monkeypatch.setenv(
            "PROZESSWERK_FEDERATION__PROVIDER__ISSUER", "https://id.example.org"
        )
        monkeypatch.setenv("PROZESSWERK_FEDERATION__PROVIDER__CLIENT_ID", "test")
        monkeypatch.setenv(
            "PROZESSWERK_FEDERATION__PROVIDER__CLIENT_SECRET", "test-only"
        )
        monkeypatch.setenv(
            "PROZESSWERK_FEDERATION__PROVIDER__CALLBACK",
            "https://example.org/callback",
        )
    with caplog.at_level(logging.WARNING):
        app = create_server()
    paths = {getattr(route, "path", None) for route in app.routes}
    assert ("/api/v1/webhooks" in paths) is (ring == "secrets")
    assert ("Webhooks are off" in caplog.text) is (ring != "secrets")
    assert "Traceback" not in caplog.text

    async def exercise() -> None:
        async with app.router.lifespan_context(app):
            await asyncio.sleep(0.1)

    asyncio.run(exercise())


@pytest.mark.parametrize("case", ["unknown_key", "wrong_key"])
def test_unreadable_secret_is_logged_by_name_with_the_repair(
    app_database: Engine, caplog: pytest.LogCaptureFixture, case: str
) -> None:
    row_id = _queue_row(app_database)
    other = CredentialKeys(
        active="old", keys={"old": SecretStr(b64encode(b"b" * 32).decode())}
    )
    with Session(app_database) as db, db.begin():
        row = db.get_one(WebhookValue, ("finance", "signing", ""))
        if case == "unknown_key":
            row.key_id = "retired"
        else:
            row.key_id, row.ciphertext = seal(other, "finance", "signing", "", _SECRET)
        assert row.ciphertext is not None
        sealed = row.ciphertext
    seen: list[httpx2.Request] = []
    with caplog.at_level(logging.ERROR), pytest.raises(DeliveryFailed) as failure:
        deliver(
            app_database,
            KEYS,
            _transport(seen),
            _resolver({"example.org": [_PUBLIC]}),
            _clock,
            row_id,
        )
    assert failure.value.error_class == "secret"
    assert _row(app_database, row_id).status == "failed"
    assert seen == []
    assert "Webhook finance has a secret that the secrets ring cannot open" in (
        caplog.text
    )
    assert "delete the webhook and create it again" in caplog.text
    assert sealed.hex() not in caplog.text


@pytest.mark.story("US-NTF-03")
def test_redirect_is_not_followed(app_database: Engine) -> None:
    row_id = _queue_row(app_database)
    seen: list[httpx2.Request] = []

    def redirect(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(302, headers={"location": "https://10.0.0.5/hook"})

    resolve = _resolver({"example.org": [_PUBLIC]})
    with pytest.raises(DeliveryFailed) as failure:
        deliver(
            app_database,
            KEYS,
            httpx2.MockTransport(redirect),
            resolve,
            _clock,
            row_id,
        )
    assert failure.value.error_class == "http_302"
    assert len(seen) == 1
