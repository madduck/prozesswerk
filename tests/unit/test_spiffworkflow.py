"""ADR-0015: test token semantics, not bundle validation or CEL."""

from pathlib import Path

import pytest
from SpiffWorkflow.bpmn.parser.BpmnParser import BpmnParser
from SpiffWorkflow.bpmn.workflow import BpmnWorkflow
from SpiffWorkflow.task import Task, TaskState

TEAM = Path("examples/team-signoff/bundle/process.bpmn").read_bytes()
CHOICE = """
  <exclusiveGateway id="route" default="fallback"/>
  <sequenceFlow id="yes" sourceRef="route" targetRef="accept">
    <conditionExpression>approved</conditionExpression>
  </sequenceFlow>
  <sequenceFlow id="fallback" sourceRef="route" targetRef="revise"/>
  <userTask id="accept"/><userTask id="revise"/>
  <sequenceFlow id="accepted" sourceRef="accept" targetRef="merge"/>
  <sequenceFlow id="revised" sourceRef="revise" targetRef="merge"/>
  <exclusiveGateway id="merge"/>
"""


def _definition(body: str) -> bytes:
    return f"""<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
        targetNamespace="https://example.org/spike">
      <process id="probe" isExecutable="true">
        <startEvent id="start"/>{body}<endEvent id="end"/>
      </process>
    </definitions>""".encode()


EXCLUSIVE = _definition(f"""
  <sequenceFlow id="begin" sourceRef="start" targetRef="route"/>
  {CHOICE}
  <sequenceFlow id="finish" sourceRef="merge" targetRef="end"/>
""")
COMBINED = _definition(f"""
  <sequenceFlow id="begin" sourceRef="start" targetRef="fork"/>
  <parallelGateway id="fork"/>
  <sequenceFlow id="first" sourceRef="fork" targetRef="route"/>
  <sequenceFlow id="second" sourceRef="fork" targetRef="review"/>
  {CHOICE}
  <userTask id="review"/>
  <sequenceFlow id="left" sourceRef="merge" targetRef="join"/>
  <sequenceFlow id="right" sourceRef="review" targetRef="join"/>
  <parallelGateway id="join"/>
  <sequenceFlow id="finish" sourceRef="join" targetRef="end"/>
""")


class RecordedDecision:
    """Supply the recorded routing result without executing an expression."""

    def __init__(self, approved: bool) -> None:
        self.approved = approved

    def evaluate(
        self, task: Task, expression: str, external_context: object = None
    ) -> bool:
        assert expression == "approved"
        return self.approved


def _replay(
    xml: bytes, approved: bool, completed: list[str]
) -> list[tuple[list[str], bool]]:
    parser = BpmnParser()
    parser.add_bpmn_str(xml)
    spec = parser.get_spec("team_signoff" if xml == TEAM else "probe")
    workflow = BpmnWorkflow(spec, script_engine=RecordedDecision(approved))
    trace = []
    for index in range(len(completed) + 1):
        workflow.do_engine_steps()
        ready = workflow.get_tasks(state=TaskState.READY)
        trace.append((sorted(t.task_spec.name for t in ready), workflow.is_completed()))
        if index < len(completed):
            (task,) = [t for t in ready if t.task_spec.name == completed[index]]
            workflow.run_task_from_id(task.id)
    return trace


@pytest.mark.parametrize(
    ("first", "second"), [("joe_task", "alice_task"), ("alice_task", "joe_task")]
)
def test_team_join(first: str, second: str) -> None:
    events = ["draft", "signoff", first, second, "finalise"]
    expected = [
        (["draft"], False),
        (["signoff"], False),
        (["alice_task", "joe_task"], False),
        ([second], False),
        (["finalise"], False),
        ([], True),
    ]
    assert _replay(TEAM, False, events) == expected
    for count in range(len(events) + 1):
        assert _replay(TEAM, False, events[:count]) == expected[: count + 1]


@pytest.mark.parametrize(("approved", "branch"), [(True, "accept"), (False, "revise")])
def test_exclusive_and_default(approved: bool, branch: str) -> None:
    assert _replay(EXCLUSIVE, approved, [branch]) == [([branch], False), ([], True)]
    for first, second in [(branch, "review"), ("review", branch)]:
        expected = [(sorted([branch, "review"]), False), ([second], False), ([], True)]
        assert _replay(COMBINED, approved, [first, second]) == expected
        assert _replay(COMBINED, approved, [first]) == expected[:2]
