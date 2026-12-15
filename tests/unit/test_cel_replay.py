"""ADR-0015: compare live CEL runs with fresh, decision-only Spiff replays."""

from collections import deque

import pytest
from cel_expr_python import cel
from SpiffWorkflow.bpmn.parser.BpmnParser import BpmnParser
from SpiffWorkflow.bpmn.workflow import BpmnWorkflow
from SpiffWorkflow.task import Task, TaskState

from .test_spiff_quorum import VOTE
from .test_spiffworkflow import COMBINED, EXCLUSIVE, TEAM

Decision = tuple[str, int | bool]
Trace = list[tuple[list[str], bool]]


class Live:
    """Use typed CEL for all expressions, with no Python fallback."""

    def __init__(self, threshold: int) -> None:
        self.values = {"actors": 3, "counted": 0, "quorum": threshold}
        self.env = cel.NewEnv(variables=dict.fromkeys(self.values, cel.Type.INT))
        self.decisions: list[Decision] = []
        self.checkpoints: list[int] = []

    def evaluate(
        self, task: Task, expression: str, external_context: object = None
    ) -> int | bool:
        compiled = self.env.compile(expression)
        result = compiled.eval(data=self.values).value()
        assert type(result) is (int if expression == "actors" else bool)
        self.decisions.append((expression, result))
        return result


class Replay:
    """Consume only recorded results, in order, and check the requested expression."""

    def __init__(self, decisions: list[Decision]) -> None:
        self.remaining = deque(decisions)

    def evaluate(
        self, task: Task, expression: str, external_context: object = None
    ) -> int | bool:
        expected, value = self.remaining.popleft()
        assert expression == expected
        return value


def _run(xml: bytes, process: str, order: list[str], engine: Live | Replay) -> Trace:
    parser = BpmnParser()
    parser.add_bpmn_str(xml)
    workflow = BpmnWorkflow(parser.get_spec(process), script_engine=engine)
    trace = []
    workflow.do_engine_steps()
    for index in range(len(order) + 1):
        ready = workflow.get_tasks(state=TaskState.READY)
        trace.append(
            (sorted(task.task_spec.bpmn_id for task in ready), workflow.is_completed())
        )
        if isinstance(engine, Live):
            engine.checkpoints.append(len(engine.decisions))
        if index == len(order):
            break
        task = next(task for task in ready if task.task_spec.bpmn_id == order[index])
        if isinstance(engine, Live):
            engine.values["counted"] += 1
        workflow.run_task_from_id(task.id)
        workflow.do_engine_steps()
    return trace


def _check(
    xml: bytes, process: str, order: list[str], threshold: int
) -> tuple[Trace, list[Decision]]:
    live = Live(threshold)
    trace = _run(xml, process, order, live)
    assert trace[-1] == ([], True)
    for n in range(len(order) + 1):
        replay = Replay(live.decisions[: live.checkpoints[n]])
        assert _run(xml, process, order[:n], replay) == trace[: n + 1]
        assert not replay.remaining
    return trace, live.decisions


@pytest.mark.parametrize(
    "first,second", [("joe_task", "alice_task"), ("alice_task", "joe_task")]
)
def test_team_replays_parallel_work(first: str, second: str) -> None:
    trace, decisions = _check(
        TEAM, "team_signoff", ["draft", "signoff", first, second, "finalise"], 1
    )
    assert trace[3] == ([second], False)
    assert trace[4] == (["finalise"], False)
    assert decisions == []


@pytest.mark.parametrize("threshold,branch", [(1, "accept"), (2, "revise")])
def test_cel_choice_and_combined_join(threshold: int, branch: str) -> None:
    condition = "quorum == 1"
    for xml, orders in [
        (EXCLUSIVE, [[branch]]),
        (COMBINED, [[branch, "review"], ["review", branch]]),
    ]:
        for order in orders:
            trace, decisions = _check(
                xml.replace(b">approved<", b">quorum == 1<"), "probe", order, threshold
            )
            assert trace[0] == (sorted(order), False)
            assert decisions == [(condition, threshold == 1)]


@pytest.mark.parametrize("threshold", [1, 2, 3])
def test_cel_quorum_cancels_and_replays(threshold: int) -> None:
    xml = VOTE.replace(b">quorum<", b">counted &gt;= quorum<")
    trace, decisions = _check(xml, "round", ["vote"] * threshold, threshold)
    assert [len(ready) for ready, _ in trace] == list(range(3, 3 - threshold, -1)) + [0]
    assert decisions == [("actors", 3)] + [
        ("counted >= quorum", n == threshold) for n in range(1, threshold + 1)
    ]
