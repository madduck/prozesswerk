"""Validate embedded JSON Schema forms without fetching external resources."""

import json
from collections.abc import Collection, Mapping
from xml.etree.ElementTree import Element

from jsonschema import Draft202012Validator, FormatChecker, SchemaError  # type: ignore[import-untyped]
from referencing import Registry
from referencing.jsonschema import DRAFT202012

from .bpmn import BPMN, PW, Document

_DIALECT = Draft202012Validator.META_SCHEMA["$id"]
POOL = "x-pw-people"
PERSON = "x-pw-person"


def _check(
    schema: object,
    definitions: dict[str, object],
    ancestors: set[int],
    people: frozenset[int] = frozenset(),
) -> None:
    if isinstance(schema, bool):
        return
    if not isinstance(schema, dict) or id(schema) in ancestors:
        raise ValueError
    if (
        "$id" in schema
        or "$dynamicRef" in schema
        or schema.get("$schema", _DIALECT) != _DIALECT
        or (id(schema) not in people and any(k.startswith("x-pw-") for k in schema))
    ):
        raise ValueError
    types = schema.get("type", [])
    if ("string" in types and "maxLength" not in schema) or (
        "array" in types and "maxItems" not in schema
    ):
        raise ValueError
    path = ancestors | {id(schema)}
    if "$ref" in schema:
        ref = schema["$ref"]
        if not ref.startswith("#/$defs/") or any(c in ref[8:] for c in "/%~"):
            raise ValueError
        _check(definitions[ref[8:]], definitions, path)
    for child in DRAFT202012.subresources_of(schema):
        _check(child, definitions, path, people)


def _schema(
    doc: Document, node: Element, code: str, *, task: bool = False
) -> dict[str, object]:
    """Read one embedded object schema, rejecting anything the validator cannot check.

    Only a task form's top-level fields may carry `x-pw-*` keywords (ADR-0092).
    """
    try:
        if len(node):
            raise ValueError
        schema = json.loads(node.text or "")
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise ValueError
        Draft202012Validator.check_schema(schema)
        properties = schema.get("properties")
        fields = properties.values() if task and isinstance(properties, dict) else ()
        people = frozenset(id(prop) for prop in fields if isinstance(prop, dict))
        _check(schema, schema.get("$defs", {}), set(), people)
    except (ValueError, KeyError, TypeError, RecursionError, SchemaError) as error:
        raise doc.error(code, node) from error
    return schema


def task_forms(doc: Document) -> dict[str, dict[str, object]]:
    """Return checked forms keyed by task ID after graph validation."""
    forms = {}
    for task in doc.process.findall(f"{{{BPMN}}}userTask"):
        nodes = task.findall(f"{{{BPMN}}}extensionElements/{{{PW}}}form")
        if not nodes:
            continue
        if len(nodes) > 1:
            raise doc.error("invalid_form", nodes[0])
        forms[task.attrib["id"]] = _schema(doc, nodes[0], "invalid_form", task=True)
    return forms


def start_form(doc: Document) -> tuple[Element, dict[str, object]] | None:
    """Return the start event's checked form and its node, if it has one."""
    (start,) = doc.process.findall(f"{{{BPMN}}}startEvent")
    nodes = start.findall(f"{{{BPMN}}}extensionElements/{{{PW}}}startForm")
    if not nodes:
        return None
    return nodes[0], _schema(doc, nodes[0], "invalid_start_form")


def _names(answer: object) -> list[str]:
    """Return the non-blank identities in one pool or lead answer."""
    items = (
        [answer]
        if isinstance(answer, str)
        else answer
        if isinstance(answer, list)
        else []
    )
    return [str(item) for item in items if item]


def pool_names(schema: Mapping[str, object] | None) -> set[str]:
    """Return the participant pools that a form's fields draw people from."""
    properties = schema.get("properties") if schema else None
    if not isinstance(properties, dict):
        return set()
    return {
        str(prop[POOL])
        for prop in properties.values()
        if isinstance(prop, dict) and POOL in prop
    }


def people_problem(
    schema: Mapping[str, object], participants: Collection[str]
) -> str | None:
    """Return the code of the first invalid people keyword, or None.

    A pool must be an array of strings that names a declared participant, and a
    lead must be a string that names a pool sibling (ADR-0092).
    """
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return None
    for prop in properties.values():
        if isinstance(prop, dict) and POOL in prop:
            items = prop.get("items")
            pool = prop[POOL]
            if (
                prop.get("type") != "array"
                or not isinstance(items, dict)
                or items.get("type") != "string"
                or not isinstance(pool, str)
                or pool not in participants
            ):
                return "invalid_pool"
    for prop in properties.values():
        if isinstance(prop, dict) and PERSON in prop:
            sibling = (
                properties.get(prop[PERSON]) if isinstance(prop[PERSON], str) else None
            )
            if (
                prop.get("type") != "string"
                or not isinstance(sibling, dict)
                or POOL not in sibling
            ):
                return "invalid_person"
    return None


def chosen_people(
    schema: Mapping[str, object] | None, data: Mapping[str, object]
) -> dict[str, list[str]]:
    """Return the people each pool or lead field names, keyed by field (ADR-0092)."""
    properties = schema.get("properties") if schema else None
    if not isinstance(properties, dict):
        return {}
    named: dict[str, list[str]] = {}
    for name, prop in properties.items():
        if isinstance(prop, dict) and (POOL in prop or PERSON in prop):
            named[name] = _names(data.get(name))
    return named


def people_errors(
    schema: Mapping[str, object],
    data: Mapping[str, object],
    pools: Mapping[str, Collection[str]],
) -> dict[str, str]:
    """Return field codes for chosen people outside their pool or not chosen.

    Call only after `form_errors` has passed, so every value has the checked type.
    """
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return {}
    errors = {}
    for name, prop in properties.items():
        if isinstance(prop, dict) and POOL in prop:
            members = pools[str(prop[POOL])]
            if any(person not in members for person in _names(data.get(name))):
                errors[name] = "not_member"
        if isinstance(prop, dict) and PERSON in prop:
            chosen = _names(data.get(str(prop[PERSON])))
            if any(person not in chosen for person in _names(data.get(name))):
                errors[name] = "not_member"
    return errors


def form_errors(
    schema: dict[str, object] | None, data: Mapping[str, object]
) -> dict[str, str]:
    """Return field codes without echoing submitted values."""
    if schema is None:
        return {key: "unexpected" for key in data}
    answered = {k: v for k, v in data.items() if v not in (None, "", [])}
    validator = Draft202012Validator(
        schema, registry=Registry(), format_checker=FormatChecker()
    )
    errors = {}
    for error in validator.iter_errors(answered):
        if error.validator == "required" and not error.path:
            errors.update(
                {k: "required" for k in error.validator_value if k not in answered}
            )
        else:
            errors[str(next(iter(error.path), ""))] = str(error.validator)
    return errors
