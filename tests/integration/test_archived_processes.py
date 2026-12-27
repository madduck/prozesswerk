"""Hide a process that is no longer used, and restore it by deploying it (ADR-0128)."""

import pytest
from sqlmodel import Session, col, select

from prozesswerk.api.problems import problem_type
from prozesswerk.db.audit import SystemEvent, SystemEventType
from prozesswerk.db.identity import Group, GroupMembership, Source

from .test_startable import _Api, _bundle, api  # noqa: F401

_NAME = "Team sign-off"
_ARCHIVE = "definitions/archive"


@pytest.fixture
def client(api: _Api) -> _Api:  # noqa: F811
    """Alice administers. Jane is a designer and may start the process."""
    with Session(api.engine) as db, db.begin():
        admins = db.exec(select(Group).where(Group.name == "Administrators")).one()
        db.add(
            GroupMembership(
                user_id=api.users["alice"].id, group_id=admins.id, source=Source.local
            )
        )
    return api


def _listed(client: _Api, query: str = "") -> set[str]:
    page = client("jane", "GET", f"definitions?limit=50{query}")
    return {item["id"] for item in page["items"]}


def _audit(client: _Api) -> list[tuple[SystemEventType, str, object]]:
    """Return the events about archiving, oldest first."""
    with Session(client.engine) as db:
        events = db.exec(
            select(SystemEvent).where(
                col(SystemEvent.type).in_(("ProcessArchived", "ProcessRestored"))
            )
        ).all()
        return sorted((e.type, e.actor, e.payload["name"]) for e in events)


@pytest.mark.story("US-OPS-04")
def test_archiving_hides_every_version_and_refuses_new_runs(client: _Api) -> None:
    first = client("jane", "POST", "definitions", upload=_bundle(variant="first"))
    second = client("jane", "POST", "definitions", upload=_bundle(variant="second"))
    other = client(
        "jane", "POST", "definitions", upload=_bundle(name="Other", variant="other")
    )
    start = {"definition_id": second["id"]}
    run = client("jane", "POST", "runs", body=start)

    client("jane", "POST", _ARCHIVE, 403, body={"name": _NAME})
    client("alice", "POST", _ARCHIVE, 404, body={"name": "Unknown"})
    assert _listed(client) == {first["id"], second["id"], other["id"]}

    # Archiving it again changes nothing and records nothing.
    for _ in range(2):
        client("alice", "POST", _ARCHIVE, 204, body={"name": _NAME})
    assert _listed(client) == {other["id"]}
    assert _listed(client, "&startable=true") == {other["id"]}
    assert _listed(client, "&archived=true") == {first["id"], second["id"]}
    alice = str(client.users["alice"].id)
    assert _audit(client) == [("ProcessArchived", alice, _NAME)]

    refused = client("jane", "POST", "runs", 409, body=start)
    assert refused["type"] == problem_type("process_archived")
    # A version stays readable, and the run in progress goes on.
    assert client("jane", "GET", f"definitions/{second['id']}")["id"] == second["id"]
    (task,) = client("jane", "GET", f"tasks?run={run['id']}")["items"]
    went_on = client(
        "jane",
        "POST",
        f"tasks/{task['id']}/submissions",
        body={"head_seq": task["head_seq"], "data": {"summary": "Draft"}},
    )
    assert went_on["head_seq"] > run["head_seq"]


@pytest.mark.story("US-OPS-04")
@pytest.mark.parametrize(("variant", "version"), [("first", 1), ("second", 2)])
def test_deploying_an_archived_process_restores_it(
    client: _Api, variant: str, version: int
) -> None:
    """Restoring needs no change: the same content gives the same version back."""
    first = client("jane", "POST", "definitions", upload=_bundle(variant="first"))
    client("alice", "POST", _ARCHIVE, 204, body={"name": _NAME})
    restored = client("jane", "POST", "definitions", upload=_bundle(variant=variant))
    assert restored["version"] == version
    assert _listed(client) == {first["id"], restored["id"]}
    assert _listed(client, "&archived=true") == set()
    client("jane", "POST", "runs", body={"definition_id": restored["id"]})
    assert _audit(client) == [
        ("ProcessArchived", str(client.users["alice"].id), _NAME),
        ("ProcessRestored", str(client.users["jane"].id), _NAME),
    ]
