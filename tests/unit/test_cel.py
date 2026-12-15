"""ADR-0056: probe the native CEL bindings, not the deployment policy."""

import pytest
from cel_expr_python import cel
from SpiffWorkflow.bpmn.parser.BpmnParser import BpmnParser
from SpiffWorkflow.bpmn.workflow import BpmnWorkflow
from SpiffWorkflow.task import Task, TaskState

from .test_spiffworkflow import COMBINED, EXCLUSIVE


def test_quorum_names_and_list_macro() -> None:
    actors = 5
    integer = cel.Type.INT
    values = {"one": 1, "majority": actors // 2 + 1, "all": actors}
    functions = [
        cel.FunctionDecl(
            name, [cel.Overload(f"pw_{name}", integer, [integer] * arity, impl=impl)]
        )
        for name, arity, impl in [
            ("one", 0, lambda: 1),
            ("majority", 0, lambda: actors // 2 + 1),
            ("all", 0, lambda: actors),
            ("count", 1, lambda n: n),
            ("percent", 1, lambda p: (actors * p + 99) // 100),
            ("min", 2, min),
        ]
    ]
    env = cel.NewEnv(variables=dict.fromkeys(values, integer), functions=functions)
    expression = env.compile(
        "one == one() && majority == majority() && all == all() && min(count(3), percent(30)) == 2 && [1,2].all(x, x > 0)"
    )
    assert expression.eval(data=values).value() is True
    with pytest.raises(RuntimeError, match="undeclared reference"):
        env.compile("unknown > 0")
    with pytest.raises(RuntimeError, match="overload"):
        env.compile("count(true)")


def test_iteration_limit_is_per_evaluation() -> None:
    env = cel.NewEnv(variables={"items": cel.Type.List(cel.Type.INT)})
    expression = env.compile("items.all(x, x >= 0)")
    for _ in range(2):
        with pytest.raises(RuntimeError, match="Iteration budget exceeded"):
            expression.eval(data={"items": [1] * 10_000})
    assert expression.eval(data={"items": [1, 2]}).value() is True


class CelDecision:
    """Evaluate a gateway condition against typed inputs on the initial run."""

    def __init__(self, votes: int) -> None:
        self.votes = votes
        self.env = cel.NewEnv(variables={"votes": cel.Type.INT})

    def evaluate(
        self, task: Task, expression: str, external_context: object = None
    ) -> bool:
        return self.env.compile(expression).eval(data={"votes": self.votes}).value()


@pytest.mark.parametrize("definition", [EXCLUSIVE, COMBINED])
@pytest.mark.parametrize(("votes", "branch"), [(2, "revise"), (3, "accept")])
def test_cel_routes_spiffworkflow(definition: bytes, votes: int, branch: str) -> None:
    parser = BpmnParser()
    parser.add_bpmn_str(definition.replace(b">approved<", b">votes >= 3<"))
    workflow = BpmnWorkflow(parser.get_spec("probe"), script_engine=CelDecision(votes))
    workflow.do_engine_steps()
    expected = {branch, "review"} if definition == COMBINED else {branch}
    assert {
        t.task_spec.name for t in workflow.get_tasks(state=TaskState.READY)
    } == expected
