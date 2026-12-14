"""Check native parallel activity cancellation with recorded quorum results."""

from collections.abc import Iterator

import pytest
from SpiffWorkflow.bpmn.parser.BpmnParser import BpmnParser
from SpiffWorkflow.bpmn.workflow import BpmnWorkflow
from SpiffWorkflow.task import Task, TaskState

VOTE = b"""<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
    targetNamespace="https://example.org/spike">
  <process id="round" isExecutable="true">
    <startEvent id="start"/>
    <sequenceFlow id="a" sourceRef="start" targetRef="vote"/>
    <userTask id="vote">
      <multiInstanceLoopCharacteristics isSequential="false">
        <loopCardinality>actors</loopCardinality>
        <completionCondition>quorum</completionCondition>
      </multiInstanceLoopCharacteristics>
    </userTask>
    <sequenceFlow id="b" sourceRef="vote" targetRef="end"/>
    <endEvent id="end"/>
  </process>
</definitions>"""


class RecordedRound:
    """Return the logged actor count and decisions, without running CEL."""

    def __init__(self, results: Iterator[bool]) -> None:
        self.results = results

    def evaluate(
        self, task: Task, expression: str, external_context: object = None
    ) -> int | bool:
        if expression == "actors":
            return 3
        assert expression == "quorum"
        return next(self.results)


@pytest.mark.parametrize("results", [(True,), (False, True), (False, False, True)])
def test_quorum_cancels_only_outstanding_instances(results: tuple[bool, ...]) -> None:
    parser = BpmnParser()
    parser.add_bpmn_str(VOTE)
    workflow = BpmnWorkflow(
        parser.get_spec("round"), script_engine=RecordedRound(iter(results))
    )
    workflow.do_engine_steps()
    votes = workflow.get_tasks(state=TaskState.READY)
    assert len(votes) == 3
    for index, reached in enumerate(results):
        workflow.run_task_from_id(votes[index].id)
        workflow.do_engine_steps()
        assert workflow.is_completed() is reached
        assert all(t.state == TaskState.COMPLETED for t in votes[: index + 1])
        outstanding = TaskState.CANCELLED if reached else TaskState.READY
        assert all(t.state == outstanding for t in votes[index + 1 :])
