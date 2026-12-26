"""Send a run back to an earlier step, and undo that (ADR-0038, ADR-0124)."""

from datetime import datetime, timedelta
from io import BytesIO
from typing import Any
from uuid import UUID
from zipfile import ZipFile

import pytest
from sqlalchemy import Engine
from sqlmodel import Session, create_engine, select

from prozesswerk.api.problems import problem_type
from prozesswerk.db.identity import Group, GroupMembership, Source, User
from prozesswerk.db.runs import Event
from prozesswerk.processes.deliverables import previous_answers

from . import test_kickoff as kickoff
from .test_kickoff import _Api, api  # noqa: F401


def _task(step: str, actor: str) -> str:
    return (
        f'<userTask id="{step}" name="{step.title()}"><extensionElements>'
        f"<pw:actor {actor}/></extensionElements></userTask>"
    )


def _flow(*pairs: tuple[str, str]) -> str:
    return "".join(
        f'<sequenceFlow id="f{number}" sourceRef="{source}" targetRef="{target}"/>'
        for number, (source, target) in enumerate(pairs)
    )


# Jane drafts. Joe does legal while Ben does price and quote. Emily signs.
_PROCESS = f"""<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
             xmlns:pw="https://prozesswerk.example/ns" id="reverts"
             targetNamespace="https://prozesswerk.example/examples">
  <process id="reverts" name="Reverts" isExecutable="true">
    <extensionElements>
      <pw:participants>
        <pw:participant name="jane" person="jane"/>
        <pw:participant name="joe" person="joe"/>
        <pw:participant name="finance" group="Finance"/>
        <pw:participant name="emily" person="emily"/>
      </pw:participants>
      <pw:startRule kind="person" ref="jane"/>
    </extensionElements>
    <startEvent id="start"/>
    {_task("draft", 'source="starter"')}
    {_task("legal", 'source="participant" ref="joe"')}
    {_task("price", 'source="participant" ref="finance"')}
    {_task("quote", 'source="participant" ref="finance"')}
    {_task("sign", 'source="participant" ref="emily"')}
    <parallelGateway id="split"/><parallelGateway id="join"/><endEvent id="end"/>
    {
    _flow(
        ("start", "draft"),
        ("draft", "split"),
        ("split", "legal"),
        ("split", "price"),
        ("price", "quote"),
        ("legal", "join"),
        ("quote", "join"),
        ("join", "sign"),
        ("sign", "end"),
    )
}
  </process>
</definitions>
"""


class _Run:
    """One run of the process, with short names for what people do in it."""

    def __init__(self, client: _Api, run_id: str) -> None:
        self.client = client
        self.id = run_id

    def head(self) -> int:
        return int(self.client("alice", "GET", f"runs/{self.id}")["head_seq"])

    def do(self, name: str, *steps: str) -> None:
        """Submit the person's task on each step in turn."""
        for step in steps:
            tasks = self.client(name, "GET", f"tasks?run={self.id}")["items"]
            (task,) = [task for task in tasks if task["step_id"] == step]
            self.client(
                name,
                "POST",
                f"tasks/{task['id']}/submissions",
                body={"head_seq": task["head_seq"]},
            )

    def back(self, name: str, step: str, status: int = 200) -> dict[str, Any]:
        body = {"target_step": step, "reason": "Wrong sum", "head_seq": self.head()}
        path = f"runs/{self.id}/revert"
        return self.client(name, "POST", path, status, body=body)

    def undo(
        self, name: str, status: int = 200, reason: str | None = None
    ) -> dict[str, Any]:
        body = {"head_seq": self.head(), "reason": reason}
        path = f"runs/{self.id}/revert/undo"
        return self.client(name, "POST", path, status, body=body)

    def seen(self, name: str = "alice") -> dict[str, Any]:
        return self.client(name, "GET", f"runs/{self.id}/activations")

    def state(self) -> dict[str, str]:
        """Return the state of each step that counts, and check it against replay."""
        report = self.client("alice", "GET", f"runs/{self.id}/replay")
        assert report["mismatches"] == []
        current = {
            item["step_id"]: item["status"]
            for item in self.seen()["items"]
            if item["status"] != "reverted"
        }
        return current | {step["id"]: "-" for step in self.seen()["upcoming"]}

    def targets(self, name: str) -> dict[str, list[str]]:
        """Return where the person may send the run back to, and what that undoes."""
        return {
            item["step_id"]: item["undoes"]
            for item in self.seen(name)["items"]
            if item["undoes"] is not None
        }


@pytest.fixture
def run(api: _Api) -> _Run:  # noqa: F811
    """Start a run as Jane. Alice administers."""
    with Session(api.engine) as db, db.begin():
        admins = db.exec(select(Group).where(Group.name == "Administrators")).one()
        db.add(
            GroupMembership(
                user_id=api.users["alice"].id, group_id=admins.id, source=Source.local
            )
        )
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", _PROCESS)
    definition = api("jane", "POST", "definitions", upload=data.getvalue())
    started = api("jane", "POST", "runs", body={"definition_id": definition["id"]})
    return _Run(api, started["id"])


def _done(*steps: str) -> dict[str, str]:
    return dict.fromkeys(steps, "done")


@pytest.mark.story("US-RUN-08")
def test_one_branch_is_redone_while_the_other_stands(run: _Run) -> None:
    run.do("jane", "draft")
    run.do("joe", "legal")
    run.do("ben", "price", "quote")
    assert run.state() == {**_done("draft", "legal", "price", "quote"), "sign": "open"}

    # Emily is on the open step, and may choose any step that leads to it.
    assert run.targets("emily") == {
        "draft": ["legal", "price", "quote", "sign"],
        "legal": ["sign"],
        "price": ["quote", "sign"],
        "quote": ["sign"],
    }
    run.back("emily", "price")
    assert run.state() == {
        **_done("draft", "legal"),
        "price": "open",
        "quote": "-",
        "sign": "-",
    }
    assert run.client("emily", "GET", f"tasks?run={run.id}")["items"] == []

    run.do("ben", "price", "quote")
    assert run.state()["sign"] == "open"
    run.do("emily", "sign")
    assert run.client("jane", "GET", f"runs/{run.id}")["status"] == "completed"
    assert run.state() == _done("draft", "legal", "price", "quote", "sign")


@pytest.mark.story("US-RUN-08")
def test_who_may_send_a_run_back(run: _Run) -> None:
    run.do("jane", "draft")
    # Joe is on legal, which only the draft leads to. The price is another branch.
    assert run.targets("joe") == {"draft": ["legal", "price"]}
    run.do("ben", "price")
    assert set(run.targets("joe")) == {"draft"}
    # Ben may take his price back while nothing after it is done.
    assert run.targets("ben") == {
        "draft": ["legal", "price", "quote"],
        "price": ["quote"],
    }
    run.back("joe", "price", 403)
    run.back("emily", "draft", 403)
    # An administrator has no right of their own here.
    assert run.targets("alice") == {}
    run.back("alice", "draft", 403)

    # Joe finished legal, and signing has not happened, so he may take it back.
    run.do("joe", "legal")
    assert run.targets("joe") == {"legal": []}
    run.do("ben", "quote")
    run.do("emily", "sign")
    # The run is complete: only the last step's person and the starter are left.
    assert run.targets("ben") == run.targets("joe") == {}
    assert run.targets("emily") == {"sign": []}
    assert set(run.targets("jane")) == {"draft", "legal", "price", "quote", "sign"}


@pytest.mark.story("US-RUN-08")
def test_a_completed_run_reopens(run: _Run) -> None:
    run.do("jane", "draft")
    run.do("joe", "legal")
    run.do("ben", "price", "quote")
    run.do("emily", "sign")
    reopened = run.back("emily", "sign")
    assert (reopened["status"], reopened["completed_at"]) == ("running", None)
    assert run.state()["sign"] == "open"
    # Now that her step is open, she may send the run further back.
    run.back("emily", "draft")
    assert run.state() == {
        "draft": "open",
        **dict.fromkeys(("legal", "price", "quote", "sign"), "-"),
    }


@pytest.mark.story("US-RUN-08")
def test_refusals_name_their_cause(run: _Run) -> None:
    path = f"runs/{run.id}/revert"
    body = {"target_step": "draft", "reason": "Wrong sum", "head_seq": run.head()}
    # A step that is not done has nothing to go back to.
    for step in ("draft", "sign", "unknown"):
        assert run.back("jane", step, 409)["type"] == problem_type("step_not_done")
    run.do("jane", "draft")
    stale = run.client("jane", "POST", path, 409, body=body)
    assert stale["type"] == problem_type("stale_revision")
    blank = {**body, "head_seq": run.head(), "reason": " "}
    run.client("jane", "POST", path, 422, body=blank)
    missing = "runs/0195f0a0-0000-7000-8000-000000000001/revert"
    run.client("jane", "POST", missing, 404, body=body)

    # Nobody can redo a step whose only person has left.
    with Session(run.client.engine) as db, db.begin():
        db.get_one(User, run.client.users["ben"].id).is_active = False
    run.client("alice", "POST", f"runs/{run.id}/cancel", body={"reason": "Over"})
    assert run.back("jane", "draft", 409)["type"] == problem_type("run_not_running")
    assert run.undo("jane", 409)["type"] == problem_type("run_not_running")
    assert run.targets("jane") == {}


@pytest.mark.story("US-RUN-08")
def test_a_step_without_an_active_person_cannot_reopen(run: _Run) -> None:
    run.do("jane", "draft")
    run.do("ben", "price", "quote")
    with Session(run.client.engine) as db, db.begin():
        db.get_one(User, run.client.users["ben"].id).is_active = False
    before = run.state()
    refused = run.back("jane", "price", 409)
    assert refused["type"] == problem_type("step_has_no_actor")
    assert run.state() == before


@pytest.mark.story("US-RUN-08")
def test_the_reason_stays_with_the_people_concerned(run: _Run) -> None:
    run.do("jane", "draft")
    run.do("joe", "legal")
    run.do("ben", "price", "quote")
    run.back("emily", "price")
    for name, reason in {
        "jane": "Wrong sum",  # The starter.
        "ben": "Wrong sum",  # On the reopened step.
        "emily": "Wrong sum",  # Sent it back.
        "alice": "Wrong sum",  # Oversight.
        "joe": None,
    }.items():
        (revert,) = run.seen(name)["reverts"]
        assert revert["reason"] == reason, name
        assert revert["by"]["display_name"] == "emily"
        assert (revert["step_id"], revert["step_name"]) == ("price", "Price")
        assert revert["undone_by"] is None
    # The person who redoes the step reads it with the task.
    (task,) = run.client("ben", "GET", f"tasks?run={run.id}")["items"]
    shown = run.client("ben", "GET", f"tasks/{task['id']}")
    assert shown["returned"] == task["returned"]
    assert shown["returned"]["reason"] == "Wrong sum"
    assert shown["returned"]["by"]["display_name"] == "emily"
    run.do("ben", "price")
    (quote,) = run.client("ben", "GET", f"tasks?run={run.id}")["items"]
    assert quote["returned"] is None


@pytest.mark.story("US-RUN-27")
def test_the_sender_undoes_a_revert_before_anyone_acts_on_it(run: _Run) -> None:
    run.do("jane", "draft")
    run.do("ben", "price", "quote")
    before = run.state()
    mine = run.client("joe", "GET", f"tasks?run={run.id}")["items"]
    assert run.undo("jane", 409)["type"] == problem_type("no_revert")

    run.back("joe", "draft")
    assert run.client("joe", "GET", f"tasks?run={run.id}")["items"] == []
    (seen,) = run.seen("joe")["reverts"]
    assert (seen["can_undo"], seen["discards"]) == (True, [])
    assert run.seen("jane")["reverts"][0]["can_undo"] is False
    run.undo("jane", 403)
    # A new name changes nothing about the steps.
    run.client("jane", "POST", f"runs/{run.id}/name", body={"name": "Other"})

    run.undo("joe")
    assert run.state() == before
    # The very same task waits again.
    again = run.client("joe", "GET", f"tasks?run={run.id}")["items"]
    assert [task["id"] for task in again] == [task["id"] for task in mine]
    (seen,) = run.seen("ben")["reverts"]
    assert (seen["undone_by"]["display_name"], seen["can_undo"]) == ("joe", False)
    assert run.undo("joe", 409)["type"] == problem_type("no_revert")
    run.do("joe", "legal")
    run.do("emily", "sign")
    assert run.state() == _done("draft", "legal", "price", "quote", "sign")


@pytest.mark.story("US-RUN-27")
def test_an_administrator_undoes_a_revert_after_new_work(run: _Run) -> None:
    run.do("jane", "draft")
    run.do("ben", "price")
    run.back("ben", "price")
    run.do("ben", "price", "quote")
    # Joe's branch went on by itself, so it does not count as work on the revert.
    run.do("joe", "legal")
    (seen,) = run.seen("ben")["reverts"]
    assert (seen["can_undo"], seen["discards"]) == (False, ["price", "quote"])
    assert run.undo("ben", 409)["type"] == problem_type("work_since_revert")
    assert run.seen("alice")["reverts"][0]["can_undo"] is True
    assert run.undo("alice", 422)["fields"] == {"reason": "required"}

    run.undo("alice", reason="The first price was right")
    # Price is done as before, quote waits as before, and legal keeps its result.
    assert run.state() == {
        **_done("draft", "legal", "price"),
        "quote": "open",
        "sign": "-",
    }
    run.do("ben", "quote")
    run.do("emily", "sign")
    assert run.client("jane", "GET", f"runs/{run.id}")["status"] == "completed"


@pytest.mark.story("US-RUN-27")
def test_undoing_continues_with_work_done_elsewhere(run: _Run) -> None:
    """Legal finishes while the quote is sent back, so signing opens on the undo."""
    run.do("jane", "draft")
    run.do("ben", "price", "quote")
    run.back("ben", "quote")
    run.do("joe", "legal")
    assert run.state()["sign"] == "-"
    run.undo("ben")
    assert run.state() == {**_done("draft", "legal", "price", "quote"), "sign": "open"}


@pytest.mark.story("US-RUN-27")
def test_reverts_are_undone_one_by_one_and_complete_the_run_again(run: _Run) -> None:
    run.do("jane", "draft")
    run.do("joe", "legal")
    run.do("ben", "price", "quote")
    run.do("emily", "sign")
    run.back("emily", "sign")
    run.back("emily", "legal")
    first, second = run.seen("emily")["reverts"]
    assert (first["can_undo"], second["can_undo"]) == (False, True)
    run.undo("emily")
    assert run.state()["sign"] == "open"
    completed = run.undo("emily")
    assert completed["status"] == "completed"
    assert run.state() == _done("draft", "legal", "price", "quote", "sign")


@pytest.mark.story("US-RUN-27")
def test_a_task_does_not_return_to_someone_who_has_left(run: _Run) -> None:
    run.do("jane", "draft")
    run.back("joe", "draft")
    with Session(run.client.engine) as db, db.begin():
        db.get_one(User, run.client.users["ben"].id).is_active = False
    refused = run.undo("joe", 409)
    assert refused["type"] == problem_type("actor_inactive")


@pytest.mark.story("US-RUN-08")
@pytest.mark.story("US-RUN-27")
def test_events_record_who_and_why(run: _Run) -> None:
    run.do("jane", "draft")
    run.back("joe", "draft")
    run.undo("joe")
    with Session(run.client.engine) as db:
        reverted, undone = db.exec(
            select(Event)
            .where(Event.type.in_(("RunReverted", "RevertUndone")))  # type: ignore[attr-defined]
            .order_by(Event.seq)  # type: ignore[arg-type]
        ).all()
    assert reverted.actor_id == undone.actor_id == run.client.users["joe"].id
    assert reverted.payload == {
        "schema_version": 1,
        "target": "draft",
        "undone": ["legal", "price"],
        "reason": "Wrong sum",
        "was_completed": False,
    }
    assert undone.payload == {
        "schema_version": 1,
        "reverted_seq": reverted.seq,
        "discarded": [],
        "reason": None,
    }


_FORM = (
    '<pw:form>{"type": "object", "properties": {"sum": '
    '{"type": "string", "maxLength": 20}}}</pw:form>'
)


@pytest.mark.story("US-RUN-09")
def test_a_reopened_form_starts_from_the_actors_own_answers(
    run: _Run, caplog: pytest.LogCaptureFixture
) -> None:
    client = run.client
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        price = 'name="Price"><extensionElements>'
        assert _PROCESS.count(price) == 1
        archive.writestr("process.bpmn", _PROCESS.replace(price, price + _FORM))
    definition = client("jane", "POST", "definitions", upload=data.getvalue())
    started = client("jane", "POST", "runs", body={"definition_id": definition["id"]})
    run = _Run(client, started["id"])
    reader = create_engine(
        client.engine.url.set(username="reader"), hide_parameters=True
    )

    def answers(name: str, source: Engine | None = reader) -> object:
        """Read the earlier answers for the person's waiting price."""
        tasks = client(name, "GET", f"tasks?run={run.id}")["items"]
        (task,) = [task for task in tasks if task["step_id"] == "price"]
        assert task["previous"] is None  # Lists carry no submitted values.
        with Session(client.engine) as db:
            return previous_answers(
                db, source, client.users[name].id, UUID(str(task["id"]))
            )

    def submit(value: str) -> None:
        (task,) = client("ben", "GET", f"tasks?run={run.id}")["items"]
        client(
            "ben",
            "POST",
            f"tasks/{task['id']}/submissions",
            body={"head_seq": task["head_seq"], "data": {"sum": value}},
        )

    try:
        run.do("jane", "draft")
        assert answers("ben") is None
        submit("100")
        run.back("ben", "price")
        assert answers("ben") == {"sum": "100"}
        # The form still opens if the values cannot be read.
        assert answers("ben", None) is None
        assert answers("ben", client.engine) is None
        assert caplog.text.count("Earlier answers are not shown") == 2

        submit("200")
        run.back("ben", "price")
        assert answers("ben") == {"sum": "200"}
        # An undone revert leaves the answer that counted as the newest.
        run.undo("alice")
        run.back("ben", "price")
        assert answers("ben") == {"sum": "200"}

        # Only waiting tasks of the reader's own carry them.
        (task,) = client("ben", "GET", f"tasks?run={run.id}")["items"]
        assert client("ben", "GET", f"tasks/{task['id']}")["previous"] is None
        with Session(client.engine) as db:
            assert (
                previous_answers(
                    db, reader, client.users["joe"].id, UUID(str(task["id"]))
                )
                is None
            )
    finally:
        reader.dispose()


@pytest.mark.story("US-DES-12")
def test_a_reopened_step_stays_due_when_it_was(
    run: _Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Time does not start again, so the step may be overdue at once (ADR-0125)."""
    client = run.client
    timers = "".join(
        f'<boundaryEvent id="due_{step}" attachedToRef="{step}" cancelActivity="false">'
        f"<timerEventDefinition><timeDuration>{time}</timeDuration>"
        "</timerEventDefinition></boundaryEvent>"
        for step, time in (("draft", "PT2H"), ("price", "PT4H"))
    )
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr(
            "process.bpmn", _PROCESS.replace("</process>", timers + "</process>")
        )
    definition = client("jane", "POST", "definitions", upload=data.getvalue())
    started = client("jane", "POST", "runs", body={"definition_id": definition["id"]})
    run = _Run(client, started["id"])
    first = kickoff.NOW + timedelta(hours=2)

    def due(step: str) -> datetime | None:
        """Read the due date everywhere it is shown, and check that they agree."""
        (item,) = [
            item
            for item in run.seen()["items"]
            if item["step_id"] == step and item["status"] == "open"
        ]
        shown = client("jane", "GET", f"runs/{run.id}")["active_steps"]
        (active,) = [active for active in shown if active["id"] == step]
        assert active["deadline_at"] == item["deadline_at"]
        name = item["waiting_on"][0]["display_name"]
        tasks = client(name, "GET", f"tasks?run={run.id}")["items"]
        assert item["deadline_at"] in [task["deadline_at"] for task in tasks]
        value = item["deadline_at"]
        return datetime.fromisoformat(value) if value else None

    assert due("draft") == first
    later = kickoff.NOW + timedelta(minutes=3)
    monkeypatch.setattr(kickoff, "NOW", later)
    run.do("jane", "draft")
    assert due("price") == later + timedelta(hours=4)
    assert due("legal") is None
    run.back("joe", "draft")
    assert due("draft") == first
    monkeypatch.setattr(kickoff, "NOW", later + timedelta(minutes=1))
    run.do("jane", "draft")
    assert due("price") == later + timedelta(hours=4)
    assert run.state()["price"] == "open"
