"""Opaque keyset cursors for paged lists (ADR-0097, ADR-0098, ADR-0100).

A pydantic validation failure is a `ValueError`, so a cursor that does not parse
raises the same error the routes map to 422.
"""

import base64
from datetime import datetime
from typing import Any, NamedTuple, TypeVar
from uuid import UUID

from pydantic import AwareDatetime, TypeAdapter

_POSITION = TypeAdapter(tuple[AwareDatetime | None, AwareDatetime, UUID])
_KEY = TypeAdapter(tuple[Any, ...])
T = TypeVar("T")


class TaskPosition(NamedTuple):
    """Where a task sits in the order: its deadline, its start and its ID."""

    deadline_at: datetime | None
    activated_at: datetime
    task_id: UUID


def encode(position: TaskPosition) -> str:
    """Return the opaque cursor for a position. Clients send it back unchanged."""
    fields = (position.deadline_at, position.activated_at, position.task_id)
    return base64.urlsafe_b64encode(_POSITION.dump_json(fields)).decode()


def decode(cursor: str) -> TaskPosition:
    """Read a cursor back into the position it names.

    Raises:
        ValueError: The cursor is not one that `encode` returns.
    """
    return TaskPosition(*_POSITION.validate_json(base64.urlsafe_b64decode(cursor)))


def encode_key(key: tuple[object, ...]) -> str:
    """Return the opaque cursor for a sort key and ID, as `encode` does for tasks."""
    return base64.urlsafe_b64encode(_KEY.dump_json(key)).decode()


def decode_key(cursor: str, shape: TypeAdapter[T]) -> T:
    """Read a cursor back into the key it names, validated against `shape`.

    Raises:
        ValueError: The cursor is not one that `encode_key` returns for `shape`.
    """
    return shape.validate_json(base64.urlsafe_b64decode(cursor))
