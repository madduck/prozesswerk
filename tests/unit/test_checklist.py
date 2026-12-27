"""Check the ordinary checklist subset against the team sign-off example."""

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from prozesswerk.notifications.templates import TemplateError
from prozesswerk.processes.bpmn import DefinitionError, required
from prozesswerk.processes.bundle import BundleError
from prozesswerk.processes.checklist import check_bundle

_EXAMPLE = Path("examples/team-signoff/bundle/process.bpmn").read_text(encoding="utf-8")
_ONE = '<pw:completion expr="one"/>'
_RULES = ["one", "majority", "all", "count(2)", "percent(60)"]
_RULE = '<pw:startRule kind="person" ref="jane"/>'


def _archive(xml: str, template: str = "Done") -> bytes:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", xml)
        archive.writestr("templates/message.txt", template)
    return data.getvalue()


@pytest.mark.parametrize("completion", [_ONE, ""])
def test_team_signoff(completion: str) -> None:
    """Explicit and default completion both require one submission."""
    xml = _EXAMPLE.replace(_ONE, completion)
    result = check_bundle(_archive(xml))
    assert result.key == result.document.process.attrib["id"] == "team_signoff"
    assert result.bundle.files["process.bpmn"] == xml.encode()
    assert result.participants["finance"].ref == "Finance"
    assert set(result.forms) == {"draft", "joe_task", "alice_task", "finalise"}
    assert result.forms["draft"]["required"] == ["summary"]


def test_modeler_output_deploys() -> None:
    """A file saved by bpmn-js passes the same checks (ADR-0107)."""
    xml = _EXAMPLE.replace(
        '<endEvent id="end"/>', '<endEvent id="end"><incoming>f</incoming></endEvent>'
    ).replace(
        "</definitions>",
        '<BPMNDiagram xmlns="http://www.omg.org/spec/BPMN/20100524/DI"/></definitions>',
    )
    assert xml.count("<incoming>") == 1
    result = check_bundle(_archive(xml))
    assert result.bundle.files["process.bpmn"] == xml.encode()


@pytest.mark.parametrize("completion", _RULES)
def test_ordinary_step_accepts_a_rule(completion: str) -> None:
    """Ordinary work may require one, some or all actors (ADR-0062)."""
    xml = _EXAMPLE.replace(_ONE, f'<pw:completion expr="{completion}"/>')
    assert set(check_bundle(_archive(xml)).forms) == {
        "draft",
        "joe_task",
        "alice_task",
        "finalise",
    }


@pytest.mark.parametrize("name", ["completion", "quorum"])
@pytest.mark.parametrize(
    "expr",
    ["", "most", "count(0)", "count(-1)", "count(1.5)", "count(many)", "count()"]
    + ["percent(0)", "percent(101)", "min(2, all)", "majority ", "1 + 1"],
)
def test_other_rules_are_refused(name: str, expr: str) -> None:
    """A rule that cannot be met or read fails at deployment."""
    rule = f'<pw:{name} expr="{expr}"/>'
    with pytest.raises(DefinitionError) as error:
        check_bundle(_archive(_EXAMPLE.replace(_ONE, rule, 1)))
    assert error.value.code == f"unsupported_{name}"


@pytest.mark.story("US-RUN-03")
@pytest.mark.parametrize(
    ("expr", "needed"),
    [
        ("one", [1, 1, 1, 1, 1]),
        ("majority", [1, 2, 2, 3, 3]),
        ("all", [1, 2, 3, 4, 5]),
        ("count(3)", [3, 3, 3, 3, 3]),
        ("percent(50)", [1, 1, 2, 2, 3]),
        ("percent(100)", [1, 2, 3, 4, 5]),
        ("percent(1)", [1, 1, 1, 1, 1]),
    ],
)
def test_how_many_a_rule_needs(expr: str, needed: list[int]) -> None:
    """Percentages round up, and a fixed number does not follow the team size."""
    assert [required(expr, actors) for actors in range(1, 6)] == needed


@pytest.mark.parametrize("quorum", _RULES)
def test_voting_step_accepts_a_rule(quorum: str) -> None:
    """A vote may require one, some or all actors (ADR-0062)."""
    xml = _EXAMPLE.replace(_ONE, f'<pw:quorum expr="{quorum}"/>')
    assert set(check_bundle(_archive(xml)).forms) == {
        "draft",
        "joe_task",
        "alice_task",
        "finalise",
    }


@pytest.mark.parametrize(
    ("quorum", "code"),
    [
        ('<pw:quorum expr="all"/>' + _ONE, "conflicting_completion"),
    ],
)
def test_voting_step_error_codes(quorum: str, code: str) -> None:
    """Only built-in quorums are accepted, and a step cannot declare both rules."""
    with pytest.raises(DefinitionError) as error:
        check_bundle(_archive(_EXAMPLE.replace(_ONE, quorum, 1)))
    assert error.value.code == code


def test_starter_actor_is_accepted() -> None:
    """A step may go to the run's starter, without a participant (ADR-0092)."""
    xml = _EXAMPLE.replace('source="participant" ref="jane"', 'source="starter"')
    assert set(check_bundle(_archive(xml)).forms) == {
        "draft",
        "joe_task",
        "alice_task",
        "finalise",
    }


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('id="team_signoff"', 'id=" "'),
        ('isExecutable="true"', 'isExecutable="false"'),
        (_RULE, ""),
        (_RULE, _RULE * 2),
        (_RULE, '<pw:startRule kind="person" ref="finance"/>'),
        (_RULE, _RULE + _ONE),
        (_ONE, _ONE * 2),
        (_ONE, _ONE + "unexpected"),
        (_ONE, "</extensionElements><extensionElements>"),
        (_ONE, '<pw:quorum expr="count(0)"/>'),
        (_ONE, "<pw:quorum/>"),
        (_ONE, '<pw:quorum expr="all"/>' + _ONE),
        (_ONE, '<pw:completion expr="one"><pw:veto/></pw:completion>'),
        (_ONE, "<pw:unknown/>"),
        ('source="participant" ref="jane"', 'source="previous"'),
        ('source="participant" ref="jane"', 'source="participant" ref="unknown"'),
        ('"type": "object"', '"type": "array"'),
        ('targetRef="draft"', 'targetRef="unknown"'),
        (
            'targetRef="draft"/>',
            'targetRef="draft"><conditionExpression>true</conditionExpression></sequenceFlow>',
        ),
        ('<parallelGateway id="fork"', '<serviceTask id="fork"'),
        ('<parallelGateway id="join"', '<exclusiveGateway id="join"'),
        ('<userTask id="draft"', '<userTask default="f1" id="draft"'),
        (
            "<endEvent",
            '<sequenceFlow id="extra" sourceRef="draft" targetRef="end"/><endEvent',
        ),
    ],
)
def test_reject_invalid_definition(old: str, new: str) -> None:
    """Reject invalid references and unsupported semantics at their source."""
    assert old in _EXAMPLE
    with pytest.raises(DefinitionError) as error:
        check_bundle(_archive(_EXAMPLE.replace(old, new, 1)))
    assert error.value.line > 0
    assert error.value.column > 0


def test_archive_and_templates() -> None:
    """Check even unused templates without granting placeholder access."""
    with pytest.raises(BundleError):
        check_bundle(b"not a zip")
    with pytest.raises(TemplateError, match="undeclared_placeholder"):
        check_bundle(_archive(_EXAMPLE, "{run_id}"))


_PEOPLE = (
    '<pw:form>{"type": "object", "required": ["people", "lead"], "properties": {'
    '"people": {"type": "array", "maxItems": 3, "items": {"type": "string",'
    ' "maxLength": 36}, "x-pw-people": "finance"},'
    '"note": {"type": "string", "maxLength": 9},'
    '"lead": {"type": "string", "maxLength": 36, "x-pw-person": "people"}}}</pw:form>'
)


def _chain(actor: str, form: str = _PEOPLE) -> bytes:
    """Build start, a people step, then a step with the given actor."""
    xml = f"""<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
      xmlns:pw="https://prozesswerk.example/ns">
  <process id="chain" isExecutable="true">
    <extensionElements>
      <pw:participants><pw:participant name="finance" group="Finance"/></pw:participants>
      <pw:startRule kind="group" ref="finance"/>
    </extensionElements>
    <startEvent id="start"/>
    <sequenceFlow id="f0" sourceRef="start" targetRef="name"/>
    <userTask id="name"><extensionElements>
      <pw:actor source="starter"/><pw:completion expr="one"/>{form}
    </extensionElements></userTask>
    <sequenceFlow id="f1" sourceRef="name" targetRef="review"/>
    <userTask id="review"><extensionElements>
      {actor}<pw:completion expr="one"/>
    </extensionElements></userTask>
    <sequenceFlow id="f2" sourceRef="review" targetRef="end"/>
    <endEvent id="end"/>
  </process>
</definitions>"""
    return _archive(xml)


def test_field_actor_names_a_required_people_field() -> None:
    """A step may take its actor from a required people field of an earlier step."""
    actor = '<pw:actor source="field" step="name" field="lead"/>'
    result = check_bundle(_chain(actor))
    assert result.forms["name"]["required"] == ["people", "lead"]


@pytest.mark.parametrize(
    ("actor", "form", "code"),
    [
        (
            '<pw:actor source="field" step="name" field="note"/>',
            _PEOPLE,
            "invalid_actor",
        ),
        (
            '<pw:actor source="field" step="name" field="nope"/>',
            _PEOPLE,
            "invalid_actor",
        ),
        (
            '<pw:actor source="field" step="review" field="lead"/>',
            _PEOPLE,
            "invalid_actor",
        ),
        (
            '<pw:actor source="field" step="other" field="lead"/>',
            _PEOPLE,
            "invalid_actor",
        ),
        ('<pw:actor source="field" step="name"/>', _PEOPLE, "invalid_actor_source"),
        (
            '<pw:actor source="field" step="name" field="lead" ref="x"/>',
            _PEOPLE,
            "invalid_actor_source",
        ),
        (
            '<pw:actor source="field" step="name" field="lead"/>',
            _PEOPLE.replace('"required": ["people", "lead"]', '"required": ["people"]'),
            "invalid_actor",
        ),
        (
            '<pw:actor source="field" step="name" field="lead"/>',
            _PEOPLE.replace('"x-pw-people": "finance"', '"x-pw-people": "other"'),
            "invalid_pool",
        ),
    ],
)
def test_field_actor_is_checked(actor: str, form: str, code: str) -> None:
    """A field actor must name a required people field of an upstream step."""
    with pytest.raises(DefinitionError) as error:
        check_bundle(_chain(actor, form))
    assert error.value.code == code


_FINANCE = '<pw:participant name="finance" group="Finance"/>'
_PEOPLE = (
    '<pw:participant name="finance">'
    '<pw:member person="joe"/><pw:member person="emily"/>'
    "</pw:participant>"
)


@pytest.mark.story("US-DES-10")
def test_people_list_may_be_a_step_actor_and_start_the_process() -> None:
    xml = _EXAMPLE.replace(_FINANCE, _PEOPLE).replace(
        _RULE, '<pw:startRule kind="people" ref="finance"/>'
    )
    result = check_bundle(_archive(xml))
    assert result.participants["finance"].kind == "people"


@pytest.mark.story("US-DES-10")
def test_start_rule_kind_must_match_the_people_list() -> None:
    xml = _EXAMPLE.replace(_FINANCE, _PEOPLE).replace(
        _RULE, '<pw:startRule kind="group" ref="finance"/>'
    )
    with pytest.raises(DefinitionError) as error:
        check_bundle(_archive(xml))
    assert error.value.code == "invalid_start_rule"


@pytest.mark.story("US-DES-10")
def test_members_belong_to_a_participant_only() -> None:
    xml = _EXAMPLE.replace(
        '<pw:actor source="participant" ref="finance"/>',
        '<pw:actor source="participant" ref="finance">'
        '<pw:member person="jane"/></pw:actor>',
    )
    with pytest.raises(DefinitionError) as error:
        check_bundle(_archive(xml))
    assert error.value.code == "unsupported_element"
