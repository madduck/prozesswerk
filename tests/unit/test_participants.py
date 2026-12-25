"""ADR-0052: validate declared participants without accessing a live directory."""

from pathlib import Path

import pytest

from prozesswerk.processes.bpmn import BPMN, PW, DefinitionError, parse_bpmn
from prozesswerk.processes.participants import Member, declared_participants


def _example(declarations: str, assignment: str) -> bytes:
    return f'''<definitions xmlns="{BPMN}" xmlns:pw="{PW}">
  <process id="test">
    <extensionElements><pw:participants>{declarations}</pw:participants></extensionElements>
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


def test_team_participants() -> None:
    doc = parse_bpmn(Path("examples/team-signoff/bundle/process.bpmn").read_bytes())
    participants = declared_participants(doc)
    assert list(participants) == ["jane", "finance", "joe", "alice", "emily"]
    assert (
        participants["finance"].kind == "group"
        and participants["finance"].ref == "Finance"
    )
    assert participants["jane"].kind == "person" and participants["jane"].ref == "jane"
    with pytest.raises(TypeError):
        participants["more"] = participants["finance"]


@pytest.mark.parametrize("source", ["starter", "previous"])
def test_non_participant_sources(source: str) -> None:
    assert not declared_participants(
        parse_bpmn(_example("", f'<pw:actor source="{source}"/>'))
    )


def test_field_source_is_not_a_declared_participant() -> None:
    """A field actor names an earlier step's field, so it declares no participant."""
    assert not declared_participants(
        parse_bpmn(_example("", '<pw:actor source="field" step="a" field="b"/>'))
    )


@pytest.mark.parametrize(
    "declaration",
    [
        "<pw:participant/>",
        '<pw:participant name="a"/>',
        '<pw:participant person="jane"/>',
        '<pw:participant name="a" person="jane" group="Finance"/>',
        '<pw:participant name="a" group=" "/>',
        '<pw:participant name="a" group="Editors" provider="local"/>',
        '<pw:participant name="a" person="jane" provider=" "/>',
        '<pw:participant name="a" person="jane"/><pw:participant name="a" group="Finance"/>',
        '<pw:participant name="a" person="jane" source="participant"/>',
    ],
)
def test_reject_ambiguous_declarations(declaration: str) -> None:
    with pytest.raises(DefinitionError, match="invalid_participant") as error:
        declared_participants(
            parse_bpmn(_example(declaration, '<pw:actor source="starter"/>'))
        )
    assert error.value.line == 3 and error.value.element == "participant"


@pytest.mark.parametrize(
    ("assignment", "code"),
    [
        ("", "actor_count"),
        ("<pw:actor/>", "invalid_actor_source"),
        ('<pw:actor source="participant"/>', "undeclared_participant"),
        ('<pw:actor source="participant" ref="undeclared"/>', "undeclared_participant"),
        ('<pw:actor source="group" ref="Finance"/>', "invalid_actor_source"),
        ('<pw:actor source="person" ref="jane"/>', "invalid_actor_source"),
        ('<pw:actor source="starter" ref="jane"/>', "invalid_actor_source"),
        ('<pw:actor source="field" step="a"/>', "invalid_actor_source"),
        (
            '<pw:actor source="previous"/><pw:actor source="starter"/>',
            "actor_count",
        ),
    ],
)
def test_reject_invalid_task_assignment(assignment: str, code: str) -> None:
    with pytest.raises(DefinitionError) as error:
        declared_participants(
            parse_bpmn(
                _example('<pw:participant name="finance" group="Finance"/>', assignment)
            )
        )
    assert error.value.code == code
    assert error.value.line == 4


@pytest.mark.story("US-DES-10")
def test_people_list_names_each_member() -> None:
    """A people list names members by subject and provider, without a group (ADR-0115)."""
    participants = declared_participants(
        parse_bpmn(
            _example(
                '<pw:participant name="party"><pw:member person="jane"/>'
                '<pw:member person="ben" provider="oidc:https://example.org"/>'
                "</pw:participant>",
                '<pw:actor source="participant" ref="party"/>',
            )
        )
    )
    party = participants["party"]
    assert party.kind == "people"
    assert party.ref is None
    assert party.members == (
        Member("jane", "local"),
        Member("ben", "oidc:https://example.org"),
    )


@pytest.mark.story("US-DES-10")
@pytest.mark.parametrize(
    "declaration",
    [
        (
            '<pw:participant name="party"><pw:member person="jane"/>'
            '<pw:member person="jane"/></pw:participant>'
        ),
        (
            '<pw:participant name="party"><pw:member person="jane" provider=" "/>'
            "</pw:participant>"
        ),
        '<pw:participant name="party"><pw:member person=" "/></pw:participant>',
        (
            '<pw:participant name="party"><pw:member person="jane" group="Finance"/>'
            "</pw:participant>"
        ),
        (
            '<pw:participant name="party" person="jane"><pw:member person="ben"/>'
            "</pw:participant>"
        ),
        (
            '<pw:participant name="party" group="Finance"><pw:member person="ben"/>'
            "</pw:participant>"
        ),
        '<pw:participant><pw:member person="jane"/></pw:participant>',
        (
            '<pw:participant name="party" group="Finance"/>'
            '<pw:participant name="party"><pw:member person="jane"/></pw:participant>'
        ),
    ],
)
def test_reject_invalid_people_lists(declaration: str) -> None:
    with pytest.raises(DefinitionError, match="invalid_participant"):
        declared_participants(
            parse_bpmn(_example(declaration, '<pw:actor source="starter"/>'))
        )


@pytest.mark.story("US-DES-10")
def test_same_subject_under_two_providers_is_two_members() -> None:
    participants = declared_participants(
        parse_bpmn(
            _example(
                '<pw:participant name="party"><pw:member person="jane"/>'
                '<pw:member person="jane" provider="oidc:https://example.org"/>'
                "</pw:participant>",
                '<pw:actor source="starter"/>',
            )
        )
    )
    assert len(participants["party"].members) == 2
