"""Validate named mail placeholders without a general expression language."""

import re
from collections.abc import Set as AbstractSet
from dataclasses import dataclass

_FIELDS = frozenset({"run_id", "step_name", "deadline", "task_id"})
_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
_MARKUP = re.compile(
    r"</?[a-zA-Z][a-zA-Z0-9:-]*(?=[\s/>])|<!--|<!DOCTYPE|https?://", re.IGNORECASE
)


class TemplateError(ValueError):
    """Report a validation code, bundle path and offending placeholder."""

    def __init__(self, code: str, path: str, placeholder: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.path = path
        self.placeholder = placeholder


@dataclass(frozen=True)
class MailFields:
    """The complete public metadata available to a notification. No form data."""

    run_id: str
    step_name: str
    task_id: str
    deadline: str


@dataclass(frozen=True)
class Template:
    """Alternating literal segments and validated metadata names."""

    _parts: tuple[str, ...]

    def body(self, fields: MailFields) -> str:
        """Insert each field as plain text without reinterpreting its value."""
        return "".join(
            getattr(fields, part) if index % 2 else part
            for index, part in enumerate(self._parts)
        )

    def subject(self, fields: MailFields) -> str:
        """Fold line breaks into header continuations after substitution."""
        return re.sub(r"\r\n|[\r\n]", "\r\n ", self.body(fields))


def compile_template(path: str, content: bytes, declared: AbstractSet[str]) -> Template:
    """Validate one size-checked bundle member for the declaring step.

    Raises:
        TemplateError: Text, syntax or allowed metadata do not match the contract.
    """
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise TemplateError("invalid_template_encoding", path) from error
    if _MARKUP.search(text):
        raise TemplateError("template_markup_or_link", path)
    forbidden = declared - _FIELDS
    if forbidden:
        raise TemplateError("forbidden_placeholder", path, min(forbidden))
    parts = _PLACEHOLDER.split(text)
    for literal in parts[::2]:
        if "{" in literal or "}" in literal:
            raise TemplateError("invalid_placeholder", path)
    for name in parts[1::2]:
        if name not in declared:
            raise TemplateError("undeclared_placeholder", path, name)
    return Template(tuple(parts))
