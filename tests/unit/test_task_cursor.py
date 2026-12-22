"""Encode and decode the opaque cursor of open task lists (ADR-0098)."""

import base64
from datetime import UTC, datetime
from uuid import UUID

import pytest

from prozesswerk.processes import cursors
from prozesswerk.processes.cursors import TaskPosition

TASK = UUID(int=7)
WHEN = datetime(2026, 1, 1, 9, 30, 15, 123456, tzinfo=UTC)


def _encoded(payload: bytes) -> str:
    return base64.urlsafe_b64encode(payload).decode()


@pytest.mark.parametrize("deadline", [None, WHEN])
def test_cursor_round_trips_the_position(deadline: datetime | None) -> None:
    position = TaskPosition(deadline, WHEN, TASK)
    cursor = cursors.encode(position)
    assert isinstance(cursor, str)
    assert cursors.decode(cursor) == position


@pytest.mark.parametrize(
    "cursor",
    [
        "",
        "not a cursor!",
        "é",
        str(TASK),
        _encoded(b"[]"),
        _encoded(b'{"a": 1}'),
        _encoded(b"\xff"),
        _encoded(b'[null, "2026-01-01T09:30:15", "' + str(TASK).encode() + b'"]'),
        _encoded(b'[null, "2026-01-01T09:30:15Z", "not-a-uuid"]'),
    ],
)
def test_cursor_that_does_not_parse_raises_value_error(cursor: str) -> None:
    with pytest.raises(ValueError):
        cursors.decode(cursor)
