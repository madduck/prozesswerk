"""Server-side checks for optional user task forms."""

from pathlib import Path

import pytest

from prozesswerk.processes.bpmn import BPMN, PW, DefinitionError, parse_bpmn
from prozesswerk.processes.forms import (
    check_defaults,
    check_links,
    fill_defaults,
    form_errors,
    link_fields,
    people_errors,
    people_problem,
    task_forms,
)


def test_checklist_forms() -> None:
    forms = task_forms(
        parse_bpmn(Path("examples/team-signoff/bundle/process.bpmn").read_bytes())
    )
    assert set(forms) == {"draft", "joe_task", "alice_task", "finalise"}
    assert not form_errors(None, {})
    assert form_errors(None, {"extra": 1}) == {"extra": "unexpected"}
    for value in (None, "", [], 123, "x" * 4097):
        assert "summary" in form_errors(forms["draft"], {"summary": value})
    assert form_errors(forms["draft"], {}) == {"summary": "required"}
    assert not form_errors(forms["finalise"], {"deliverable": "ready"})


def _forms(content: str) -> dict[str, dict[str, object]]:
    return task_forms(
        parse_bpmn(
            f'''<definitions xmlns="{BPMN}" xmlns:pw="{PW}"><process>
    <userTask id="a"><extensionElements>{content}</extensionElements></userTask>
    </process></definitions>'''.encode()
        )
    )


@pytest.mark.parametrize(
    "content",
    [
        "<pw:form/>",
        "<pw:form/><pw:form/>",
        "<pw:form><pw:x/></pw:form>",
        *[
            f"<pw:form>{value}</pw:form>"
            for value in [
                "[]",
                "{}",
                '{"type":"object","required":1}',
                '{"type":"object","properties":{"a":{"type":"string"}}}',
                '{"type":"object","properties":{"a":{"type":"array"}}}',
                '{"type":"object","$ref":"https://example.org/other"}',
                '{"type":"object","$ref":"#/missing"}',
                '{"type":"object","$ref":"#"}',
                '{"type":"object","$ref":"#/$defs/missing"}',
                '{"type":"object","$defs":{"a":{"$ref":"#/$defs/a"}}}',
                '{"type":"object","$schema":"https://example.org/schema"}',
            ]
        ],
    ],
)
def test_invalid_form(content: str) -> None:
    with pytest.raises(DefinitionError, match="invalid_form") as error:
        _forms(content)
    assert error.value.line == 2


def test_local_reference_and_zero() -> None:
    schema = _forms(
        """<pw:form>{"type":"object","additionalProperties":false,"$defs":{"item":{"type":"integer"}},"properties":{"items":{"type":"array","maxItems":2,"items":{"$ref":"#/$defs/item"}}}}</pw:form>"""
    )["a"]
    assert not form_errors(schema, {"items": [0]})
    assert form_errors(schema, {"items": [1, 2, 3]}) == {"items": "maxItems"}
    assert form_errors(schema, {"items": ["x"]}) == {"items": "type"}


_PEOPLE: dict[str, object] = {
    "type": "object",
    "required": ["people", "lead"],
    "properties": {
        "people": {
            "type": "array",
            "minItems": 1,
            "maxItems": 3,
            "uniqueItems": True,
            "items": {"type": "string", "maxLength": 36},
            "x-pw-people": "finance",
        },
        "lead": {"type": "string", "maxLength": 36, "x-pw-person": "people"},
    },
}


@pytest.mark.parametrize(
    ("data", "errors"),
    [
        ({"people": ["a"], "lead": "a"}, {}),
        ({"people": ["a", "b"], "lead": "b"}, {}),
        ({"people": ["a", "c"], "lead": "a"}, {"people": "not_member"}),
        ({"people": ["a"], "lead": "b"}, {"lead": "not_member"}),
        ({"people": ["c"], "lead": "c"}, {"people": "not_member"}),
    ],
)
def test_chosen_people_must_belong_to_their_pool(
    data: dict[str, object], errors: dict[str, str]
) -> None:
    """Chosen people come from the pool, and the lead from the chosen people."""
    assert form_errors(_PEOPLE, data) == {}
    assert people_errors(_PEOPLE, data, {"finance": {"a", "b"}}) == errors


def test_duplicates_and_blanks_are_form_errors() -> None:
    """Uniqueness and required fields are checked before pool membership."""
    assert form_errors(_PEOPLE, {"people": ["a", "a"], "lead": "a"}) == {
        "people": "uniqueItems"
    }
    assert form_errors(_PEOPLE, {"people": [], "lead": ""}) == {
        "people": "required",
        "lead": "required",
    }


@pytest.mark.parametrize(
    ("prop", "code"),
    [
        (
            {"type": "array", "items": {"type": "string"}, "x-pw-people": "x"},
            "invalid_pool",
        ),
        ({"type": "string", "x-pw-people": "finance"}, "invalid_pool"),
        (
            {"type": "array", "items": {"type": "integer"}, "x-pw-people": "finance"},
            "invalid_pool",
        ),
        ({"type": "string", "x-pw-person": "other"}, "invalid_person"),
    ],
)
def test_people_keywords_must_name_declared_pools_and_siblings(
    prop: dict[str, object], code: str
) -> None:
    """A pool must be a declared participant; a lead must name a pool sibling."""
    people = {"type": "array", "items": {"type": "string"}, "x-pw-people": "finance"}
    schema = {"type": "object", "properties": {"people": people, "lead": prop}}
    assert people_problem(schema, ["finance"]) == code
    assert people_problem(_PEOPLE, ["finance"]) is None


def test_people_keywords_are_refused_outside_task_fields() -> None:
    """A start form and nested schemas cannot draw people from a pool."""
    with pytest.raises(DefinitionError) as error:
        task_forms(
            parse_bpmn(
                f'''<definitions xmlns="{BPMN}" xmlns:pw="{PW}"><process>
    <userTask id="a"><extensionElements><pw:form>{{"type": "object",
      "properties": {{"list": {{"type": "array", "maxItems": 2,
      "items": {{"type": "string", "x-pw-people": "finance"}}}}}}}}</pw:form>
    </extensionElements></userTask></process></definitions>'''.encode()
            )
        )
    assert error.value.code == "invalid_form"


_LINK: dict[str, object] = {
    "type": "object",
    "properties": {
        "url": {"type": "string", "format": "uri", "maxLength": 100},
        "note": {"type": "string", "maxLength": 100},
    },
}


@pytest.mark.story("US-RUN-25")
@pytest.mark.parametrize(
    ("url", "valid"),
    [
        ("https://example.org", True),
        ("https://example.org:8443/a?b=c#d", True),
        ("HTTPS://example.org/", True),
        ("http://example.org/", False),
        ("javascript:alert(1)", False),
        ("//example.org/", False),
        ("https://", False),
        ("https://[", False),
        ("https://example.org:port/", False),
        ("https://user@example.org/", False),
        ("https://user:secret@example.org/", False),
        ("https://example.org/a b", False),
        ("https://example.org/\n", False),
        ("https://example.org/\x01", False),
    ],
)
def test_links_must_be_https_without_credentials(url: str, valid: bool) -> None:
    """The same rule decides what is accepted and what is reported as a link."""
    assert form_errors(_LINK, {"url": url}) == ({} if valid else {"url": "format"})
    assert link_fields(_LINK, {"url": url, "note": url}) == (["url"] if valid else [])


def test_only_text_in_a_link_field_is_a_link() -> None:
    """A wrong type is reported as such, and old values cannot become links."""
    assert form_errors(_LINK, {"url": 1}) == {"url": "type"}
    assert link_fields(_LINK, {"url": 1}) == []
    assert link_fields({"type": "object"}, {"url": "https://example.org"}) == []


@pytest.mark.parametrize(
    ("field", "valid"),
    [
        ('{"type":"string","format":"uri","maxLength":99}', True),
        (
            '{"type":"string","format":"uri","maxLength":99,"enum":["https://a.example"]}',
            True,
        ),
        ('{"format":"uri"}', False),
        ('{"type":["string","null"],"format":"uri","maxLength":99}', False),
        *[
            (f'{{"type":"string","format":"uri","maxLength":99,{values}}}', False)
            for values in (
                '"enum":["http://example.org"]',
                '"const":"javascript:alert(1)"',
                '"default":"example.org"',
                '"default":1',
            )
        ],
        (
            '{"type":"array","maxItems":2,"items":{"format":"uri"}}',
            False,
        ),
    ],
)
def test_link_fields_are_checked_at_deployment(field: str, valid: bool) -> None:
    """A link is a string, and the values that a form offers are valid links."""
    doc = parse_bpmn(
        f'''<definitions xmlns="{BPMN}" xmlns:pw="{PW}"><process>
    <startEvent id="s"/><userTask id="a"><extensionElements>
    <pw:form>{{"type":"object","properties":{{"url":{field}}}}}</pw:form>
    </extensionElements></userTask></process></definitions>'''.encode()
    )
    forms = task_forms(doc)  # Reading an old definition does not check links.
    if valid:
        check_links(doc, forms)
        return
    with pytest.raises(DefinitionError, match="invalid_form"):
        check_links(doc, forms)


@pytest.mark.story("US-DES-13")
@pytest.mark.parametrize(
    ("field", "valid"),
    [
        ('{"type":"string","maxLength":9,"default":"draft"}', True),
        ('{"type":"string","maxLength":9,"default":""}', True),
        ('{"type":"integer","default":3}', True),
        ('{"type":"number","minimum":0,"default":0.5}', True),
        ('{"type":"boolean","default":false}', True),
        ('{"type":"string","maxLength":9,"enum":["a","b"],"default":"a"}', True),
        ('{"type":"string","maxLength":9,"x-pw-internal":true}', True),
        ('{"type":"string","maxLength":9,"x-pw-internal":false}', True),
        (
            '{"type":"string","maxLength":9,"default":"x","x-pw-read-only":true}',
            True,
        ),
        ('{"type":"integer","default":0,"x-pw-read-only":true}', True),
        ('{"type":"boolean","default":false,"x-pw-read-only":true}', True),
        ('{"type":"string","maxLength":9,"x-pw-read-only":false}', True),
        ('{"type":"string","maxLength":9,"default":"x","x-pw-read-only":1}', False),
        ('{"type":"string","maxLength":9,"x-pw-internal":"yes"}', False),
        ('{"type":"string","maxLength":4,"default":"toolong"}', False),
        ('{"type":"string","maxLength":9,"enum":["a"],"default":"b"}', False),
        ('{"type":"integer","default":1.5}', False),
        ('{"type":"integer","minimum":1,"default":0}', False),
        ('{"type":"number","maximum":1,"default":2}', False),
        ('{"type":"string","maxLength":9,"default":1}', False),
        ('{"type":"string","maxLength":9,"default":null}', False),
        ('{"type":"boolean","default":"false"}', False),
        ('{"type":"string","maxLength":9,"x-pw-read-only":true}', False),
        ('{"type":"string","maxLength":9,"default":"","x-pw-read-only":true}', False),
        ('{"type":"string","maxLength":9,"default":"x","x-pw-read-only":"yes"}', False),
        (
            '{"type":"array","maxItems":2,"items":{"type":"string","maxLength":9},"default":["a"]}',
            False,
        ),
        (
            '{"type":"array","items":{"type":"string","maxLength":9},"x-pw-read-only":true,"default":["a"],"maxItems":2}',
            False,
        ),
    ],
)
def test_defaults_and_read_only_are_checked_at_deployment(
    field: str, valid: bool
) -> None:
    """A default fits its field, and read-only needs a non-empty default."""
    doc = parse_bpmn(
        f'''<definitions xmlns="{BPMN}" xmlns:pw="{PW}"><process>
    <startEvent id="s"/><userTask id="a"><extensionElements>
    <pw:form>{{"type":"object","properties":{{"note":{field}}}}}</pw:form>
    </extensionElements></userTask></process></definitions>'''.encode()
    )
    forms = task_forms(doc)
    if valid:
        check_defaults(doc, forms)
        return
    with pytest.raises(DefinitionError, match="invalid_form"):
        check_defaults(doc, forms)


_DEFAULTS: dict[str, object] = {
    "type": "object",
    "required": ["note"],
    "properties": {
        "code": {
            "type": "string",
            "maxLength": 9,
            "default": "ABC",
            "x-pw-read-only": True,
        },
        "note": {"type": "string", "maxLength": 9, "default": "hello"},
        "ok": {"type": "boolean", "default": False},
        "count": {"type": "integer", "default": 0},
        "empty": {"type": "string", "maxLength": 9, "default": ""},
        "plain": {"type": "string", "maxLength": 9},
    },
}
_FILLED = {"code": "ABC", "note": "hello", "ok": False, "count": 0}


@pytest.mark.story("US-RUN-28")
@pytest.mark.parametrize(
    ("data", "stored"),
    [
        ({}, _FILLED),
        ({"code": "ABC", "note": "x"}, _FILLED | {"note": "x"}),
        ({"ok": True, "count": 3}, _FILLED | {"ok": True, "count": 3}),
        # A blank clears an ordinary field, but never a read-only one.
        ({"code": None, "note": None}, _FILLED | {"note": None}),
        ({"code": "", "note": ""}, _FILLED | {"note": ""}),
    ],
)
def test_defaults_fill_only_what_was_left_out(
    data: dict[str, object], stored: dict[str, object]
) -> None:
    """A missing key takes the default, and an explicit blank stays unanswered."""
    given = data.copy()
    assert fill_defaults(_DEFAULTS, data) == (stored, {})
    assert data == given


@pytest.mark.story("US-RUN-28")
def test_a_read_only_field_refuses_another_value() -> None:
    """The refusal names the field."""
    assert fill_defaults(_DEFAULTS, {"code": "XYZ"})[1] == {"code": "read_only"}


@pytest.mark.parametrize(
    "field",
    [
        {"type": "string", "maxLength": 9, "x-pw-read-only": True},
        {"type": "string", "maxLength": 2, "default": "long", "x-pw-read-only": True},
        {"type": "array", "maxItems": 2, "default": ["a"]},
        True,
    ],
)
def test_older_definitions_ignore_defaults_that_deployment_now_refuses(
    field: object,
) -> None:
    """Runs of a definition from before the check can still be submitted."""
    schema: dict[str, object] = {"type": "object", "properties": {"note": field}}
    assert fill_defaults(schema, {}) == ({}, {})
    assert fill_defaults(schema, {"note": "x"}) == ({"note": "x"}, {})


@pytest.mark.parametrize("schema", [None, {"type": "object"}])
def test_forms_without_fields_have_no_defaults(
    schema: dict[str, object] | None,
) -> None:
    """The data stay as sent."""
    assert fill_defaults(schema, {"note": "x"}) == ({"note": "x"}, {})
