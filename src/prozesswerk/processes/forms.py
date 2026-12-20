"""Validate embedded JSON Schema forms without fetching external resources."""

import json
from collections.abc import Mapping
from xml.etree.ElementTree import Element

from jsonschema import Draft202012Validator, FormatChecker, SchemaError  # type: ignore[import-untyped]
from referencing import Registry
from referencing.jsonschema import DRAFT202012

from .bpmn import BPMN, PW, Document

_DIALECT = Draft202012Validator.META_SCHEMA["$id"]


def _check(schema: object, definitions: dict[str, object], ancestors: set[int]) -> None:
    if isinstance(schema, bool):
        return
    if not isinstance(schema, dict) or id(schema) in ancestors:
        raise ValueError
    if (
        "$id" in schema
        or "$dynamicRef" in schema
        or schema.get("$schema", _DIALECT) != _DIALECT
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
        _check(child, definitions, path)


def _schema(doc: Document, node: Element, code: str) -> dict[str, object]:
    """Read one embedded object schema, rejecting anything the validator cannot check."""
    try:
        if len(node):
            raise ValueError
        schema = json.loads(node.text or "")
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise ValueError
        Draft202012Validator.check_schema(schema)
        _check(schema, schema.get("$defs", {}), set())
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
        forms[task.attrib["id"]] = _schema(doc, nodes[0], "invalid_form")
    return forms


def start_form(doc: Document) -> tuple[Element, dict[str, object]] | None:
    """Return the start event's checked form and its node, if it has one."""
    (start,) = doc.process.findall(f"{{{BPMN}}}startEvent")
    nodes = start.findall(f"{{{BPMN}}}extensionElements/{{{PW}}}startForm")
    if not nodes:
        return None
    return nodes[0], _schema(doc, nodes[0], "invalid_start_form")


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
