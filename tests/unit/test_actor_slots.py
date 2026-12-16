"""ADR-0052: validate declared actor slots without accessing a live directory."""

from pathlib import Path

import pytest

from prozesswerk.processes.actors import actor_slots
from prozesswerk.processes.bpmn import BPMN, PW, DefinitionError, parse_bpmn


def _example(declarations: str, assignment: str) -> bytes:
    return f'''<definitions xmlns="{BPMN}" xmlns:pw="{PW}">
  <process id="test">
    <extensionElements><pw:actors>{declarations}</pw:actors></extensionElements>
    <userTask id="review"><extensionElements>{assignment}</extensionElements></userTask>
  </process>
</definitions>'''.encode()


def test_team_tasks_use_completion_without_ballots() -> None:
    process = parse_bpmn(
        Path("examples/team-signoff/bundle/process.bpmn").read_bytes()
    ).process
    tasks = process.findall(f"{{{BPMN}}}userTask")
    assert len(tasks) == 5
    for task in tasks:
        assert task.find(f".//{{{PW}}}completion[@expr='one']") is not None
        assert task.find(f".//{{{PW}}}quorum") is None
        assert task.find(f".//{{{PW}}}choices") is None


def test_team_slots() -> None:
    doc = parse_bpmn(Path("examples/team-signoff/bundle/process.bpmn").read_bytes())
    slots = actor_slots(doc)
    assert list(slots) == ["jane", "finance", "joe", "alice", "emily"]
    assert slots["finance"].kind == "group" and slots["finance"].ref == "Finance"
    assert slots["jane"].kind == "person" and slots["jane"].ref == "jane"
    with pytest.raises(TypeError):
        slots["more"] = slots["finance"]


@pytest.mark.parametrize("source", ["starter", "previous"])
def test_non_slot_sources(source: str) -> None:
    assert not actor_slots(parse_bpmn(_example("", f'<pw:actor source="{source}"/>')))


@pytest.mark.parametrize(
    "declaration",
    [
        "<pw:actor/>",
        '<pw:actor name="a"/>',
        '<pw:actor person="jane"/>',
        '<pw:actor name="a" person="jane" group="Finance"/>',
        '<pw:actor name="a" group=" "/>',
        '<pw:actor name="a" group="Editors" provider="local"/>',
        '<pw:actor name="a" person="jane" provider=" "/>',
        '<pw:actor name="a" person="jane"/><pw:actor name="a" group="Finance"/>',
        '<pw:actor name="a" person="jane" source="slot"/>',
    ],
)
def test_reject_ambiguous_declarations(declaration: str) -> None:
    with pytest.raises(DefinitionError, match="invalid_actor_slot") as error:
        actor_slots(parse_bpmn(_example(declaration, '<pw:actor source="starter"/>')))
    assert error.value.line == 3 and error.value.element == "actor"


@pytest.mark.parametrize(
    "assignment",
    [
        "",
        "<pw:actor/>",
        '<pw:actor source="slot"/>',
        '<pw:actor source="slot" ref="undeclared"/>',
        '<pw:actor source="group" ref="Finance"/>',
        '<pw:actor source="person" ref="jane"/>',
        '<pw:actor source="starter" ref="jane"/>',
        '<pw:actor source="previous"/><pw:actor source="starter"/>',
    ],
)
def test_reject_invalid_task_assignment(assignment: str) -> None:
    with pytest.raises(DefinitionError, match="actor") as error:
        actor_slots(
            parse_bpmn(
                _example('<pw:actor name="finance" group="Finance"/>', assignment)
            )
        )
    assert error.value.line == 4
