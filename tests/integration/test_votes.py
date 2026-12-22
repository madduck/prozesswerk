"""Count votes from the people a run names, and close the round when all have counted."""

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from sqlmodel import Session, select

from prozesswerk.api.problems import problem_type
from prozesswerk.db.identity import Group, GroupMembership, Source

from .test_kickoff import _Api, api  # noqa: F401

_EXAMPLE = Path("examples/finance-approval/bundle/process.bpmn")


def _bundle() -> bytes:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.write(_EXAMPLE, "process.bpmn")
    return data.getvalue()


def _submit(
    client: _Api,
    user: str,
    run_id: str,
    data: dict[str, object] | None = None,
    status: int = 200,
) -> dict[str, object]:
    """Submit the user's only waiting task with the run's current revision."""
    (task,) = client(user, "GET", f"tasks?run={run_id}")["items"]
    head = client(user, "GET", f"runs/{run_id}")["head_seq"]
    return client(
        user,
        "POST",
        f"tasks/{task['id']}/submissions",
        status,
        body={"head_seq": head, "data": data or {}},
    )


@pytest.fixture
def run(api: _Api) -> tuple[_Api, str, dict[str, str]]:  # noqa: F811
    """Deploy the finance bundle, add Emily to Finance and Alice to Auditors, start as Ben."""
    with Session(api.engine) as db, db.begin():
        finance = db.exec(select(Group).where(Group.name == "Finance")).one()
        auditors = Group(name="Auditors")
        db.add(auditors)
        db.flush()
        db.add_all(
            [
                GroupMembership(
                    user_id=api.users["emily"].id,
                    group_id=finance.id,
                    source=Source.local,
                ),
                GroupMembership(
                    user_id=api.users["alice"].id,
                    group_id=auditors.id,
                    source=Source.local,
                ),
            ]
        )
    api("jane", "POST", "definitions", upload=_bundle())
    definition = api("jane", "GET", "definitions?limit=1")["items"][0]
    run_id = api("ben", "POST", "runs", body={"definition_id": definition["id"]})["id"]
    ids = {name: str(user.id) for name, user in api.users.items()}
    return api, run_id, ids


def test_named_people_count_and_the_last_count_completes_the_run(
    run: tuple[_Api, str, dict[str, str]],
) -> None:
    """The round stays open until every named person has counted, then the run ends."""
    client, run_id, ids = run
    _submit(
        client,
        "ben",
        run_id,
        {"people": [ids["ben"], ids["emily"]], "lead": ids["emily"]},
    )
    _submit(client, "emily", run_id, {"url": "https://example.org/doc"})

    (vote,) = client("ben", "GET", f"tasks?run={run_id}")["items"]
    assert vote["step_id"] == "vote"
    _submit(client, "ben", run_id)
    assert client("ben", "GET", f"tasks?run={run_id}")["items"] == []
    again = client(
        "ben",
        "POST",
        f"tasks/{vote['id']}/submissions",
        409,
        body={
            "head_seq": client("ben", "GET", f"runs/{run_id}")["head_seq"],
            "data": {},
        },
    )
    assert again["type"] == problem_type("already_submitted")
    assert client("ben", "GET", f"runs/{run_id}")["status"] == "running"

    _submit(client, "emily", run_id)
    assert client("ben", "GET", f"runs/{run_id}")["status"] == "completed"
    assert client("alice", "GET", f"runs/{run_id}/replay")["mismatches"] == []
