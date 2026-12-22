"""Sign and frame webhook deliveries as Standard Webhooks (ADR-0023, ADR-0093)."""

import json
from datetime import UTC, datetime
from uuid import UUID

from prozesswerk.db.runs import Event
from prozesswerk.notifications.delivery import envelope, sign

# The secret decodes to 32 bytes of "k". The expected value is HMAC-SHA256 over
# "msg_1.1767000000." followed by the body, computed outside this code.
_SECRET = "whsec_a2tra2tra2tra2tra2tra2tra2tra2tra2tra2tra2s="
_KNOWN = "v1,wL09skfs97ncpmW/CCz0dhPEYB8c03i+FvFS6PXiJ90="


def test_signature_matches_a_known_vector() -> None:
    body = b'{"specversion":"1.0"}'
    assert sign(_SECRET, "msg_1", 1767000000, body) == _KNOWN


def test_signature_changes_with_the_timestamp_and_the_body() -> None:
    assert sign(_SECRET, "msg_1", 1767000001, b"{}") != sign(
        _SECRET, "msg_1", 1767000000, b"{}"
    )
    assert sign(_SECRET, "msg_1", 1767000000, b"{}") != sign(
        _SECRET, "msg_1", 1767000000, b"{ }"
    )


def test_envelope_is_a_cloudevent_without_extra_fields() -> None:
    run = UUID(int=7)
    event = Event(
        run_id=run,
        seq=3,
        definition_id=UUID(int=1),
        type="TaskSubmitted",
        payload={"schema_version": 1, "task_id": "t"},
        recorded_at=datetime(2026, 12, 22, 12, tzinfo=UTC),
    )
    body = json.loads(envelope("Draft", "finance", event))
    assert body == {
        "specversion": "1.0",
        "id": f"{run}:3",
        "source": "urn:prozesswerk:engine",
        "type": "prozesswerk.TaskSubmitted",
        "subject": str(run),
        "time": "2026-12-22T12:00:00+00:00",
        "datacontenttype": "application/json",
        "process": "Draft",
        "webhook": "finance",
        "seq": 3,
        "data": {"schema_version": 1, "task_id": "t"},
    }
