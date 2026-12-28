"""Abstain from a vote, and close it by hand (ADR-0040, ADR-0129)."""

from datetime import timedelta
from io import BytesIO
from typing import Any
from uuid import uuid4
from zipfile import ZipFile

import pytest
from sqlmodel import Session, col, select

from prozesswerk.api.problems import problem_type
from prozesswerk.db.identity import User
from prozesswerk.db.runs import Event
from prozesswerk.notifications.delivery import envelope
from prozesswerk.processes import escalation

from . import test_kickoff as kickoff
from .test_blocks import _BLOCK, _COUNT, _FIX, _started, _Votes
from .test_kickoff import _Api, api  # noqa: F401

# Joe and Emily vote. Without approval, Ben fixes it.
_ABSTAIN = _FIX.replace("<pw:veto/>", "<pw:veto/><pw:note/>")
_CLOSED = _ABSTAIN.replace(
    "<pw:note/>", '<pw:note/><pw:close source="participant" ref="ben"/>'
)
_NOTE = {"choice": "note"}


def _open(client: _Api, name: str) -> list[dict[str, Any]]:
    """Return the votes that the person may close."""
    items: list[dict[str, Any]] = client(name, "GET", "activations")["items"]
    return items


def _close(run: _Votes, name: str, status: int = 200) -> dict[str, Any]:
    """Close the run's vote as this person."""
    (vote,) = [i for i in run.seen()["items"] if i["status"] == "open"]
    body: dict[str, object] = {"head_seq": run.head()}
    return run.client(
        name, "POST", f"activations/{vote['id']}/close", status, body=body
    )


@pytest.mark.story("US-RUN-06")
def test_a_vote_with_too_few_approvals_falls_short(api: _Api) -> None:  # noqa: F811
    run = _started(api, _ABSTAIN)
    (task,) = run.client("joe", "GET", "tasks")["items"]
    assert (task["can_abstain"], task["can_block"]) == (True, True)
    run.answer("joe", {**_NOTE, "reason": "I wrote it"})
    assert run.state()["vote"] == "open"
    run.answer("emily", _COUNT)

    # It takes the path of a block, but nobody blocked it.
    assert run.state() == {"draft": "done", "vote": "done", "fix": "open"}
    (task,) = run.client("ben", "GET", "tasks")["items"]
    assert task["unapproved"]["outcome"] == "expired"
    assert [(a["choice"], a["reason"]) for a in task["unapproved"]["answers"]] == [
        ("note", "I wrote it")
    ]
    assert run.votes("ben") == [("joe", "note", "I wrote it"), ("emily", "count", None)]
    assert run.votes("emily") == [("joe", None, None), ("emily", "count", None)]


@pytest.mark.story("US-RUN-06")
def test_abstaining_changes_neither_an_approval_nor_a_block(api: _Api) -> None:  # noqa: F811
    run = _started(api, _ABSTAIN.replace('expr="all"', 'expr="one"'))
    run.answer("joe", _NOTE)
    assert run.state()["vote"] == "open"
    run.answer("emily", _COUNT)
    assert run.state()["publish"] == "open"
    run.back("jane", "vote")
    run.answer("joe", _NOTE)
    run.answer("emily", _BLOCK)
    (task,) = run.client("ben", "GET", "tasks")["items"]
    assert task["unapproved"]["outcome"] == "veto"
    assert [a["reason"] for a in task["unapproved"]["answers"]] == [None, "No total"]


@pytest.mark.story("US-RUN-06")
def test_what_an_abstention_needs(api: _Api) -> None:  # noqa: F811
    run = _started(api, _FIX)
    run.answer("joe", _NOTE, 403)
    run = _again(run, _ABSTAIN)
    run.answer("joe", {**_NOTE, **_COUNT}, 422)
    run.answer("joe", _NOTE, 404, by="emily")
    # Whoever records it for someone else must say why.
    refused = run.answer("joe", _NOTE, 422, by="alice")
    assert refused["fields"] == {"reason": "required"}
    run.answer("joe", {**_NOTE, "reason": "He called"}, by="alice")
    assert run.votes("alice") == [("joe", "note", "He called")]
    with Session(run.client.engine) as db:
        events = db.exec(select(Event).order_by(col(Event.seq))).all()
    assert b"He called" not in b"".join(envelope("P", "h", event) for event in events)


def _again(run: _Votes, xml: str) -> _Votes:
    """Start a run of another version, with the same people."""
    client = run.client
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", xml)
    definition = client("jane", "POST", "definitions", upload=data.getvalue())
    started = client("jane", "POST", "runs", body={"definition_id": definition["id"]})
    fresh = _Votes(client, started["id"])
    fresh.do("jane", "draft")
    return fresh


@pytest.mark.story("US-RUN-10")
def test_a_vote_waits_for_whoever_closes_it(api: _Api) -> None:  # noqa: F811
    run = _started(api, _CLOSED)
    (vote,) = _open(run.client, "ben")
    assert (vote["run_id"], vote["step_name"]) == (run.id, "Vote")
    assert _open(run.client, "joe") == []
    run.answer("joe", _COUNT)
    run.answer("emily", _COUNT)
    # Everyone has approved, and it still waits.
    assert run.state()["vote"] == "open"
    (vote,) = _open(run.client, "ben")
    tally = {"needed": 2, "approvals": 2, "blocks": 0, "abstentions": 0, "waiting": 0}
    assert vote["tally"] == tally
    assert vote["head_seq"] == run.head()

    # Ben sees how people voted, and that he may close it. Joe does neither.
    for name, seen, votes in (
        ("ben", tally, [("joe", "count", None), ("emily", "count", None)]),
        ("joe", None, [("joe", "count", None), ("emily", None, None)]),
    ):
        (item,) = [i for i in run.seen(name)["items"] if i["step_id"] == "vote"]
        assert (item["tally"], item["can_close"]) == (seen, name == "ben")
        assert run.votes(name) == votes
    (draft,) = [i for i in run.seen("alice")["items"] if i["step_id"] == "draft"]
    assert draft["tally"] is None

    _close(run, "ben")
    assert run.state() == {"draft": "done", "vote": "done", "publish": "open"}
    assert _open(run.client, "ben") == []
    # Ben has no task in this run, but he can still see it.
    assert run.client("ben", "GET", f"runs/{run.id}")["status"] == "running"


@pytest.mark.story("US-RUN-10")
@pytest.mark.parametrize(
    ("answers", "outcome"),
    [([], "expired"), ([("joe", _COUNT)], "expired"), ([("joe", _BLOCK)], "veto")],
)
def test_closing_early(
    api: _Api,  # noqa: F811
    answers: list[tuple[str, dict[str, object]]],
    outcome: str,
) -> None:
    run = _started(api, _CLOSED)
    for name, body in answers:
        run.answer(name, body)
    _close(run, "ben")
    assert run.state() == {"draft": "done", "vote": "done", "fix": "open"}
    assert run.client("emily", "GET", f"tasks?run={run.id}")["items"] == []
    (task,) = run.client("ben", "GET", f"tasks?run={run.id}")["items"]
    assert task["unapproved"]["outcome"] == outcome


@pytest.mark.story("US-RUN-10")
def test_who_may_close_and_when(api: _Api) -> None:  # noqa: F811
    run = _started(api, _CLOSED)
    # Not the voters, and not an administrator.
    for name in ("joe", "alice"):
        _close(run, name, 403)
    path = f"activations/{uuid4()}/close"
    run.client("ben", "POST", path, 404, body={"head_seq": 1})
    (vote,) = _open(run.client, "ben")
    path = f"activations/{vote['activation_id']}/close"
    run.answer("joe", _COUNT)
    # Someone voted since Ben looked.
    stale = run.client("ben", "POST", path, 409, body={"head_seq": vote["head_seq"]})
    assert stale["type"] == problem_type("stale_revision")

    run.back("jane", "draft")
    assert _open(run.client, "ben") == []
    gone = run.client("ben", "POST", path, 409, body={"head_seq": run.head()})
    assert gone["type"] == problem_type("activation_closed")
    run.client("alice", "POST", f"runs/{run.id}/cancel", body={"reason": "Over"})
    ended = run.client("ben", "POST", path, 409, body={"head_seq": run.head()})
    assert ended["type"] == problem_type("run_not_running")


@pytest.mark.story("US-RUN-10")
def test_the_starter_can_close_and_the_vote_starts_again(api: _Api) -> None:  # noqa: F811
    """Without a majority, the same people vote once more."""
    source = _FIX.replace(
        "<pw:veto/>", '<pw:note/><pw:close source="starter"/>'
    ).replace(
        'targetRef="fix" pw:outcome="veto"', 'targetRef="vote" pw:outcome="expired"'
    )
    start = source.index('    <userTask id="fix"')
    source = source[:start] + source[source.index("  </process>") :]
    run = _started(api, source)
    run.answer("joe", _NOTE)
    _close(run, "jane")
    assert run.state() == {"draft": "done", "vote": "open", "publish": "-"}
    (back,) = run.seen("joe")["reverts"]
    assert (back["blocked_step_id"], back["blocked_outcome"]) == ("vote", "expired")
    (task,) = run.client("joe", "GET", f"tasks?run={run.id}")["items"]
    # Joe learns that the vote fell short, but not who else abstained.
    assert task["unapproved"]["outcome"] == "expired"
    assert task["unapproved"]["answers"] == []
    assert run.votes("emily")[0] == ("joe", None, None)
    run.answer("joe", _COUNT)
    run.answer("emily", _COUNT)
    _close(run, "jane")
    assert run.state()["publish"] == "open"


@pytest.mark.story("US-RUN-10")
def test_a_vote_needs_someone_to_close_it(api: _Api) -> None:  # noqa: F811
    run = _started(api, _CLOSED, draft=False)
    with Session(api.engine) as db, db.begin():
        db.get_one(User, api.users["ben"].id).is_active = False
    (task,) = run.client("jane", "GET", "tasks")["items"]
    path = f"tasks/{task['id']}/submissions"
    run.client("jane", "POST", path, 422, body={"head_seq": task["head_seq"]})


@pytest.mark.story("US-RUN-10")
def test_votes_to_close_are_paged(api: _Api) -> None:  # noqa: F811
    run = _started(api, _CLOSED)
    others = [run]
    for _ in range(2):
        definition = api("jane", "GET", "definitions?limit=1")["items"][0]
        started = api("jane", "POST", "runs", body={"definition_id": definition["id"]})
        others.append(_Votes(api, started["id"]))
        others[-1].do("jane", "draft")
    found: list[str] = []
    cursor = ""
    for _ in others:
        page = api("ben", "GET", f"activations?limit=1{cursor}")
        found += [item["run_id"] for item in page["items"]]
        cursor = f"&cursor={page['next_cursor']}"
    assert page["next_cursor"] is None
    assert sorted(found) == sorted(other.id for other in others)
    api("ben", "GET", "activations?cursor=nonsense", 422)


@pytest.mark.story("US-RUN-06")
def test_people_named_in_a_vote_come_from_an_approval(api: _Api) -> None:  # noqa: F811
    """Joe abstains first and names nobody. Emily's choice counts."""
    form = _ABSTAIN[_ABSTAIN.index("<pw:form>") : _ABSTAIN.index("</pw:form>")]
    pick = (
        '<pw:form>{"type": "object", "required": ["who"], "properties": {"who": '
        '{"type": "array", "maxItems": 2, "items": {"type": "string",'
        ' "maxLength": 36}, "x-pw-people": "panel"}}}'
    )
    publish = '<userTask id="publish" name="Publish"><extensionElements>\n      '
    source = (
        _ABSTAIN.replace(form, pick)
        .replace('expr="all"', 'expr="one"')
        .replace(
            publish + '<pw:actor source="starter"/>',
            publish + '<pw:actor source="field" step="vote" field="who"/>',
        )
    )
    run = _started(api, source)
    run.answer("joe", _NOTE)
    run.answer("emily", {"data": {"who": [str(api.users["joe"].id)]}})
    assert run.state()["publish"] == "open"
    (task,) = run.client("joe", "GET", f"tasks?run={run.id}")["items"]
    assert task["step_id"] == "publish"


@pytest.mark.story("US-RUN-10")
@pytest.mark.story("US-RUN-27")
def test_closing_a_vote_counts_as_work_since_a_revert(api: _Api) -> None:  # noqa: F811
    run = _started(api, _CLOSED)
    _close(run, "ben")
    run.back("jane", "vote")
    _close(run, "ben")
    (seen,) = run.seen("jane")["reverts"]
    assert (seen["can_undo"], seen["discards"]) == (False, ["vote"])
    assert run.undo("jane", 409)["type"] == problem_type("work_since_revert")


@pytest.mark.story("US-RUN-10")
def test_the_only_closer_keeps_the_account(api: _Api) -> None:  # noqa: F811
    run = _started(api, _CLOSED)
    path = f"users/{api.users['ben'].id}/deactivate"
    refused = api("alice", "POST", path, 409, body={"reason": "Left"})
    assert refused["type"] == problem_type("user_closes_open_vote")
    _close(run, "ben")
    # The vote is over, but the next step waits for Ben.
    refused = api("alice", "POST", path, 409, body={"reason": "Left"})
    assert refused["type"] == problem_type("user_has_waiting_tasks")


_DUE = (
    '<boundaryEvent id="vote_due" attachedToRef="vote"><timerEventDefinition>'
    "<timeDuration>PT4H</timeDuration></timerEventDefinition></boundaryEvent>"
)


def _timed(xml: str) -> str:
    return xml.replace("  </process>", _DUE + "</process>")


def _late(run: _Votes, monkeypatch: pytest.MonkeyPatch, **by: float) -> None:
    """Let time pass, and let the engine look."""
    monkeypatch.setattr(kickoff, "NOW", kickoff.NOW + timedelta(**by))
    escalation.sweep(run.client.engine, kickoff.NOW)


@pytest.mark.story("US-RUN-10")
def test_silence_at_the_due_date_is_no_approval(
    api: _Api,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = _started(api, _timed(_FIX))
    (task,) = run.client("joe", "GET", "tasks")["items"]
    assert task["next_escalation"] == "end"
    run.answer("joe", _COUNT)
    _late(run, monkeypatch, hours=4)
    assert run.state() == {"draft": "done", "vote": "done", "fix": "open"}
    (task,) = run.client("ben", "GET", "tasks")["items"]
    assert (task["unapproved"]["outcome"], task["unapproved"]["answers"]) == (
        "deadline",
        [],
    )
    (vote,) = [i for i in run.seen()["items"] if i["step_id"] == "vote"]
    assert vote["out_of_time"] is True


@pytest.mark.story("US-RUN-10")
def test_a_block_stays_a_block_at_the_due_date(
    api: _Api,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = _started(api, _timed(_FIX))
    run.answer("joe", _BLOCK)
    _late(run, monkeypatch, hours=4)
    (task,) = run.client("ben", "GET", "tasks")["items"]
    assert task["unapproved"]["outcome"] == "veto"
    assert [a["reason"] for a in task["unapproved"]["answers"]] == ["No total"]


@pytest.mark.story("US-RUN-10")
def test_the_due_date_closes_an_approved_vote_for_its_closer(
    api: _Api,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = _started(api, _timed(_CLOSED))
    run.answer("joe", _COUNT)
    run.answer("emily", _COUNT)
    _late(run, monkeypatch, hours=3)
    (waiting,) = _open(run.client, "ben")
    assert waiting["next_escalation"] == "end"
    # When the time has come, the vote is no longer his to close.
    monkeypatch.setattr(kickoff, "NOW", kickoff.NOW + timedelta(hours=1))
    assert _close(run, "ben", 409)["type"] == problem_type("deadline_passed")
    _late(run, monkeypatch)
    assert _open(run.client, "ben") == []
    assert run.state() == {"draft": "done", "vote": "done", "publish": "open"}
    (vote,) = [i for i in run.seen()["items"] if i["step_id"] == "vote"]
    assert vote["out_of_time"] is False


@pytest.mark.story("US-RUN-10")
def test_a_vote_that_starts_again_late_waits_for_people(
    api: _Api,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The path leads back to the vote, and it does not go round for ever."""
    fix = _FIX[_FIX.index('    <userTask id="fix"') : _FIX.index("  </process>")]
    again = _FIX.replace(fix, "").replace('targetRef="fix"', 'targetRef="vote"')
    run = _started(api, _timed(again))
    _late(run, monkeypatch, hours=4)
    assert run.state() == {"draft": "done", "vote": "open", "publish": "-"}
    _late(run, monkeypatch, days=9)
    run.answer("joe", _COUNT)
    run.answer("emily", _COUNT)
    assert run.state()["publish"] == "open"
