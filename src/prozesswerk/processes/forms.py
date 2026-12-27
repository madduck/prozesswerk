"""Validate embedded JSON Schema forms without fetching external resources."""

import json
import re
from collections.abc import Collection, Iterator, Mapping
from datetime import date, datetime, timedelta
from functools import cache
from urllib.parse import urlsplit
from xml.etree.ElementTree import Element
from zoneinfo import ZoneInfo, available_timezones

from jsonschema import Draft202012Validator, FormatChecker, SchemaError  # type: ignore[import-untyped]
from referencing import Registry
from referencing.jsonschema import DRAFT202012

from .bpmn import BPMN, PW, Document
from .deadlines import timed_steps

_DIALECT = Draft202012Validator.META_SCHEMA["$id"]
POOL = "x-pw-people"
PERSON = "x-pw-person"


_DATE = "x-pw-default-date"
_TIME = "x-pw-default-time"
_READ_ONLY = "x-pw-read-only"
_INTERNAL = "x-pw-internal"
_DEFAULT_TYPES = ("string", "integer", "number", "boolean")
_ZONE = f"{{{PW}}}timeZone"
_WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_zones = cache(available_timezones)
_formats = FormatChecker()
# The names are from the OpenAPI registry. JSON Schema's own `time` and `date-time`
# need seconds and an offset (ADR-0130).
_CLOCK = "time-local"
_DATE_TIME = "date-time-local"
_HH_MM = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")


def _is_link(value: object) -> bool:
    """Accept an `https` URL with a host and no credentials (ADR-0082).

    The library ignores `uri` without an extra package. A value that is not text
    passes, because its type is a separate error.
    """
    if not isinstance(value, str):
        return True
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and bool(parts.hostname)
        and port != 0
        and parts.username is None
        and parts.password is None
        and "\\" not in value  # Browsers read it as a slash.
        and all(c.isprintable() and not c.isspace() for c in value)
    )


_formats.checks("uri")(_is_link)


def _is_time(value: object) -> bool:
    """Accept hours and minutes. A value that is not text has a separate error."""
    return not isinstance(value, str) or _HH_MM.fullmatch(value) is not None


def _is_date_time(value: object) -> bool:
    """Accept a date and a time to the minute, joined by `T`."""
    if not isinstance(value, str):
        return True
    day, _, time = value.partition("T")
    return bool(_formats.conforms(day, "date")) and _is_time(time)


_formats.checks(_CLOCK)(_is_time)
_formats.checks(_DATE_TIME)(_is_date_time)


def _subschemas(schema: object) -> Iterator[dict[str, object]]:
    """Yield a checked schema and every schema inside it."""
    pending: list[object] = [schema]
    while pending:
        schema = pending.pop()
        if isinstance(schema, dict):
            pending.extend(DRAFT202012.subresources_of(schema))
            yield schema


def check_links(doc: Document, forms: Mapping[str, dict[str, object]]) -> None:
    """Check link fields at deployment, not when reading old definitions."""
    for node in doc.process:
        for schema in _subschemas(forms.get(node.get("id", ""), {})):
            if schema.get("format") != "uri":
                continue
            offered = [schema[key] for key in ("const", "default") if key in schema]
            choices = schema.get("enum", [])
            assert isinstance(choices, list)  # The schema was checked.
            if schema.get("type") != "string" or not all(
                isinstance(value, str) and _is_link(value)
                for value in [*offered, *choices]
            ):
                raise doc.error(_form_code(node), node)


def link_fields(
    schema: Mapping[str, object], values: Mapping[str, object]
) -> list[str]:
    """Return the top-level link fields whose value is a link.

    Values are checked again, because older ones predate the check.
    """
    properties = schema.get("properties", {})
    assert isinstance(properties, dict)  # Deployment checked the schema.
    return [
        name
        for name, field in properties.items()
        if isinstance(field, dict)
        and field.get("format") == "uri"
        and isinstance(values.get(name), str)
        and _is_link(values[name])
    ]


def _form_code(node: Element) -> str:
    return "invalid_form" if node.tag == f"{{{BPMN}}}userTask" else "invalid_start_form"


def time_zone(doc: Document) -> str | None:
    """Return the zone that the dates and times of a process are in, if it names one."""
    return doc.process.get(_ZONE)


def check_dates(doc: Document, forms: Mapping[str, dict[str, object]]) -> None:
    """Check dates and times at deployment, not when reading old definitions.

    A time is local to the process, so its form needs a time zone (ADR-0130).
    """
    zone = time_zone(doc)
    if zone is not None and zone not in _zones():
        raise doc.error("invalid_time_zone", doc.process)
    timed = timed_steps(doc)
    for node in doc.process:
        form = forms.get(node.get("id", ""), {})
        if zone is None and any(
            schema.get("format") in (_CLOCK, _DATE_TIME) for schema in _subschemas(form)
        ):
            raise doc.error("invalid_time_zone", doc.process)
        fields = form.get("properties")
        if not isinstance(fields, dict):
            continue
        code = _form_code(node)
        for field in fields.values():
            if not isinstance(field, dict):
                continue
            if not field.keys() & {_DATE, _TIME}:
                if (
                    field.get("format") == "date"
                    and "default" in field
                    and (
                        not isinstance(field["default"], str)
                        or not FormatChecker().conforms(field["default"], "date")
                    )
                ):
                    raise doc.error(code, node)
                continue
            if zone is None:
                raise doc.error("invalid_time_zone", doc.process)
            both = field.get("format") == _DATE_TIME
            if (
                field.get("type") != "string"
                or not (both or field.get("format") == "date")
                or field["maxLength"] < (16 if both else 10)
                or field.keys() & {"default", "enum", PERSON, "$ref"}
            ):
                raise doc.error(code, node)
            if _TIME in field and not (
                both and isinstance(field[_TIME], str) and _is_time(field[_TIME])
            ):
                raise doc.error(code, node)
            if _DATE not in field:
                continue
            rule = field[_DATE]
            # `default` needs both parts, so a fixed date without a time goes here.
            if both and isinstance(rule, str) and _formats.conforms(rule, "date"):
                continue
            if not isinstance(rule, dict) or len(rule) != 1:
                raise doc.error(code, node)
            key, value = next(iter(rule.items()))
            if not (
                (
                    key == "days_from_activation"
                    and type(value) is int
                    and abs(value) <= 365000
                )
                or (key == "next_weekday" and value in _WEEK)
                or (
                    key == "days_before_deadline"
                    and node.get("id") in timed
                    and type(value) is int
                    and 0 <= value <= 365000
                )
            ):
                raise doc.error(code, node)


def _has_default(schema: Mapping[str, object], field: Mapping[str, object]) -> bool:
    """Tell whether a field has a default that fits its type, format and limits."""
    return (
        "default" in field
        and field.get("type") in _DEFAULT_TYPES
        and PERSON not in field
        and Draft202012Validator(
            {**field, "$defs": schema.get("$defs", {})},
            registry=Registry(),
            format_checker=_formats,
        ).is_valid(field["default"])
    )


def check_defaults(doc: Document, forms: Mapping[str, dict[str, object]]) -> None:
    """Check defaults at deployment, not when reading old definitions (ADR-0126)."""
    for node in doc.process:
        schema = forms.get(node.get("id", ""), {})
        fields = schema.get("properties")
        if not isinstance(fields, dict):
            continue
        for field in fields.values():
            if not isinstance(field, dict):
                continue
            read_only = field.get(_READ_ONLY, False)
            if (
                type(read_only) is not bool
                or type(field.get(_INTERNAL, False)) is not bool
                or ("default" in field and not _has_default(schema, field))
                or (read_only and field.get("default", "") == "")
            ):
                raise doc.error(_form_code(node), node)


def fill_defaults(
    schema: Mapping[str, object] | None, data: Mapping[str, object]
) -> tuple[dict[str, object], dict[str, str]]:
    """Return the data with defaults for missing fields, and codes for refused ones.

    An explicit blank clears an ordinary field. A read-only field always takes its
    default. A default that does not fit is ignored, because definitions from
    before the deployment check can have one (ADR-0126).
    """
    filled = dict(data)
    errors: dict[str, str] = {}
    properties = schema.get("properties") if schema else None
    if schema is None or not isinstance(properties, dict):
        return filled, errors
    for name, field in properties.items():
        if (
            not isinstance(field, dict)
            or field.get("default", "") == ""
            or not _has_default(schema, field)
        ):
            continue
        read_only = field.get(_READ_ONLY) is True
        if name not in data or (read_only and data[name] in (None, "", [])):
            filled[name] = field["default"]
        elif read_only and data[name] != field["default"]:
            errors[name] = "read_only"
    return filled, errors


def date_defaults(
    doc: Document,
    form: dict[str, object] | None,
    at: datetime,
    due: datetime | None = None,
) -> dict[str, str] | None:
    """Resolve calendar offsets once per activation or start-form request.

    ``due`` is when the step is due, for dates that count back from it. The result
    has a time only if the field suggests one.
    """
    zone = time_zone(doc)
    fields = form.get("properties") if form else None
    if not zone or not isinstance(fields, dict):
        return None
    anchor = at.astimezone(ZoneInfo(zone)).date()
    result = {}
    for name, field in fields.items():
        if isinstance(field, dict) and _DATE in field:
            rule = field[_DATE]
            start = anchor
            if isinstance(rule, str):
                start, days = date.fromisoformat(rule), 0
            elif "days_before_deadline" in rule:
                assert due is not None  # Deployment checked that the step has one.
                start = due.astimezone(ZoneInfo(zone)).date()
                days = -rule["days_before_deadline"]
            elif "next_weekday" in rule:
                days = (_WEEK.index(rule["next_weekday"]) - anchor.weekday()) % 7 or 7
            else:
                days = rule["days_from_activation"]
            day = (start + timedelta(days=days)).isoformat()
            result[name] = f"{day}T{field[_TIME]}" if _TIME in field else day
    return result or None


def with_defaults(
    form: dict[str, object] | None, defaults: dict[str, str] | None
) -> dict[str, object] | None:
    """Replace rules with literals without changing a shared task schema.

    A date without its time is not a whole answer. It stays a suggestion for the
    date part instead of a `default`, which a submission would store.
    """
    if not defaults:
        return form
    assert form and isinstance(form["properties"], dict)
    fields = form["properties"].copy()
    for name, value in defaults.items():
        field = fields[name].copy()
        if field["format"] == _DATE_TIME and _TIME not in field:
            field[_DATE] = value
        else:
            field["default"] = value
            del field[_DATE]
            field.pop(_TIME, None)
        fields[name] = field
    return {**form, "properties": fields}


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


def _schema(doc: Document, node: Element, code: str) -> dict[str, object]:
    """Read one embedded object schema, rejecting anything the validator cannot check.

    Only a form's top-level fields may carry `x-pw-*` keywords (ADR-0092).
    """
    try:
        if len(node):
            raise ValueError
        schema = json.loads(node.text or "")
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise ValueError
        Draft202012Validator.check_schema(schema)
        properties = schema.get("properties")
        fields = properties.values() if isinstance(properties, dict) else ()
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
        forms[task.attrib["id"]] = _schema(doc, nodes[0], "invalid_form")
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
        schema, registry=Registry(), format_checker=_formats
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
