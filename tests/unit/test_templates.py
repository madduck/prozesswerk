"""T-17 and T-25: only declared, non-sensitive fields reach plain text mail."""

from email import policy
from email.parser import Parser

import pytest

from prozesswerk.notifications.templates import (
    MailFields,
    TemplateError,
    compile_template,
)

PATH = "templates/reminder.txt"
FIELDS = MailFields(
    run_id="run", step_name="Review {task_id}", task_id="task", deadline="noon"
)


def test_plain_text_substitution_is_not_recursive() -> None:
    template = compile_template(
        PATH,
        "Prüfen: {step_name}\n{task_id} {task_id} – {deadline} ({run_id})".encode(),
        {"step_name", "task_id", "run_id", "deadline"},
    )
    assert template.body(FIELDS) == "Prüfen: Review {task_id}\ntask task – noon (run)"
    assert compile_template(PATH, b"1 < 2", set()).body(FIELDS) == "1 < 2"


def test_t17_fold_all_header_breaks_after_substitution() -> None:
    template = compile_template(PATH, b"Reminder: {step_name}\nNext", {"step_name"})
    fields = MailFields(
        run_id="run",
        step_name="Review\r\nBcc: other@example.org\nCc: more@example.org\rFrom: fake@example.org",
        task_id="task",
        deadline="",
    )
    subject = template.subject(fields)
    assert subject.count("\r\n ") == 4
    message = Parser(policy=policy.default).parsestr(f"Subject: {subject}\r\n\r\n")
    assert list(message.keys()) == ["Subject"]
    assert "Bcc:" in message["Subject"]
    assert template.body(fields) == "Reminder: " + fields.step_name + "\nNext"


@pytest.mark.parametrize(
    "placeholder",
    [
        "form",
        "password",
        "step_name.__class__",
        "task_id[0]",
        "step_name!r",
        "step_name:1000",
        "step_name | upper",
        "1+2",
        "",
    ],
)
def test_t25_forbid_non_metadata_even_when_declared(placeholder: str) -> None:
    with pytest.raises(TemplateError) as error:
        compile_template(PATH, ("{" + placeholder + "}").encode(), {placeholder})
    assert error.value.path == PATH
    assert error.value.placeholder == placeholder


def test_step_must_declare_each_field() -> None:
    with pytest.raises(TemplateError, match="undeclared_placeholder") as error:
        compile_template(PATH, b"Hi {step_name} {deadline}", {"step_name"})
    assert error.value.placeholder == "deadline"
    assert error.value.path == PATH


@pytest.mark.parametrize(
    "body",
    [
        b"{missing",
        b"extra}",
        b"{{step_name}}",
        b"{% if x %}",
        b"\xff",
        b"<p>Hello</p>",
        b'<img src="https://example.org">',
        b"Go to https://example.org/tasks/1",
    ],
)
def test_reject_invalid_templates(body: bytes) -> None:
    with pytest.raises(TemplateError):
        compile_template(PATH, body, {"step_name"})
