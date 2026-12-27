"""End a step when enough people have answered (ADR-0062)."""

import pytest
from sqlmodel import Session

from prozesswerk.api.problems import problem_type
from prozesswerk.db.identity import User

from .test_blocks import _FIX, _started, _Votes
from .test_kickoff import _Api, api  # noqa: F401

_PANEL = '<pw:member person="joe"/><pw:member person="emily"/>'


def _voting(client: _Api, rule: str) -> _Votes:
    """Start a run whose vote is up to five people."""
    more = "".join(f'<pw:member person="{n}"/>' for n in ("jane", "ben", "alice"))
    source = _FIX.replace(_PANEL, _PANEL + more).replace(
        '<pw:quorum expr="all"/>', f'<pw:quorum expr="{rule}"/>'
    )
    return _started(client, source)


_YES = {"data": {"note": "Fine"}}
_NO = {"choice": "veto", "reason": "No total"}


@pytest.mark.story("US-RUN-03")
@pytest.mark.parametrize("rule", ["majority", "count(3)", "percent(60)"])
def test_the_third_of_five_approvals_ends_the_vote(
    api: _Api,  # noqa: F811
    rule: str,
) -> None:
    run = _voting(api, rule)
    for name in ("joe", "emily"):
        run.answer(name, _YES)
        assert run.state()["vote"] == "open"
    run.answer("alice", _YES)
    assert run.state() == {"draft": "done", "vote": "done", "publish": "open"}
    # The others are no longer asked.
    assert run.client("ben", "GET", f"tasks?run={run.id}")["items"] == []


@pytest.mark.story("US-RUN-03")
@pytest.mark.story("US-RUN-28")
def test_a_majority_does_not_outvote_a_block(api: _Api) -> None:  # noqa: F811
    run = _voting(api, "majority")
    run.answer("joe", _NO)
    for name in ("emily", "alice", "ben"):
        assert run.state()["vote"] == "open"
        run.answer(name, _YES)
    assert run.state() == {"draft": "done", "vote": "done", "fix": "open"}


@pytest.mark.story("US-RUN-03")
def test_a_step_does_not_open_with_too_few_people(api: _Api) -> None:  # noqa: F811
    """The rule is not lowered. Whoever finishes the step before it learns why."""
    with Session(api.engine) as db, db.begin():
        db.get_one(User, api.users["emily"].id).is_active = False
    run = _started(api, _FIX.replace('expr="all"', 'expr="count(2)"'), draft=False)
    (task,) = run.client("jane", "GET", f"tasks?run={run.id}")["items"]
    path = f"tasks/{task['id']}/submissions"
    body: dict[str, object] = {"head_seq": task["head_seq"]}
    refused = run.client("jane", "POST", path, 409, body=body)
    assert refused["type"] == problem_type("too_few_actors")
    assert run.state()["draft"] == "open"
    with Session(api.engine) as db, db.begin():
        db.get_one(User, api.users["emily"].id).is_active = True
    run.do("jane", "draft")
    assert run.state()["vote"] == "open"
