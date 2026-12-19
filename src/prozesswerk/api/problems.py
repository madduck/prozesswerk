"""RFC 9457 problem types and their OpenAPI declarations (ADR-0073)."""

from typing import Any

from pydantic import BaseModel, ConfigDict

# Matches the BPMN extension namespace. The URI identifies; it need not resolve.
BASE = "https://prozesswerk.example/problems/"


def problem_type(name: str) -> str:
    """Return the stable type URI for an engine problem name."""
    return BASE + name


class Problem(BaseModel):
    """An RFC 9457 problem; specific types add extension members."""

    model_config = ConfigDict(extra="allow")

    type: str
    title: str
    status: int


_SCHEMA = Problem.model_json_schema()


def problems(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """Declare error statuses as ``application/problem+json`` responses."""
    return {
        status: {
            "description": "Problem",
            "content": {"application/problem+json": {"schema": _SCHEMA}},
        }
        for status in statuses
    }
