"""Validate the webhooks a process declares in its bundle (ADR-0093)."""

from io import BytesIO
from zipfile import ZipFile

import pytest

from prozesswerk.processes.bpmn import DefinitionError
from prozesswerk.processes.checklist import check_bundle


def _bundle(extension: str, task_extension: str = "") -> bytes:
    xml = f"""<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
  xmlns:pw="https://prozesswerk.example/ns">
  <process id="draft" name="Draft">
    <extensionElements>
      <pw:participants><pw:participant name="author" person="jane"/></pw:participants>
      <pw:startRule kind="person" ref="author"/>
      {extension}
    </extensionElements>
    <startEvent id="start"/>
    <sequenceFlow id="a" sourceRef="start" targetRef="write"/>
    <userTask id="write"><extensionElements>
      <pw:actor source="participant" ref="author"/>
      {task_extension}
    </extensionElements></userTask>
    <sequenceFlow id="b" sourceRef="write" targetRef="end"/>
    <endEvent id="end"/>
  </process>
</definitions>""".encode()
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", xml)
    return data.getvalue()


def test_declared_webhooks_keep_their_events_in_order() -> None:
    checked = check_bundle(
        _bundle(
            '<pw:webhook name="finance" events="TaskSubmitted RunStarted"/>'
            '<pw:webhook name="audit-log" events="RunCancelled"/>'
        )
    )
    assert checked.webhooks == {
        "finance": ("TaskSubmitted", "RunStarted"),
        "audit-log": ("RunCancelled",),
    }


def test_step_events_can_name_steps() -> None:
    checked = check_bundle(
        _bundle(
            '<pw:webhook name="finance"'
            ' events="StepCompleted::write RunCompleted TaskCreated"/>'
        )
    )
    assert checked.webhooks == {
        "finance": ("StepCompleted::write", "RunCompleted", "TaskCreated")
    }


def test_process_without_declarations_has_none() -> None:
    assert check_bundle(_bundle("")).webhooks == {}


@pytest.mark.parametrize(
    ("extension", "code"),
    [
        ('<pw:webhook name="Finance" events="RunStarted"/>', "invalid_webhook"),
        ('<pw:webhook name="-finance" events="RunStarted"/>', "invalid_webhook"),
        ('<pw:webhook name="finance_1" events="RunStarted"/>', "invalid_webhook"),
        ('<pw:webhook name="finance" events=""/>', "invalid_webhook"),
        ('<pw:webhook name="finance"/>', "invalid_webhook"),
        ('<pw:webhook name="finance" events="RunCreated"/>', "invalid_webhook"),
        (
            '<pw:webhook name="finance" events="RunStarted RunStarted"/>',
            "invalid_webhook",
        ),
        (
            (
                '<pw:webhook name="finance" events="RunStarted"/>'
                '<pw:webhook name="finance" events="RunCancelled"/>'
            ),
            "duplicate_webhook",
        ),
        (
            '<pw:webhook name="finance" events="StepCompleted::missing"/>',
            "unknown_webhook_step",
        ),
        (
            '<pw:webhook name="finance" events="StepCompleted::start"/>',
            "unknown_webhook_step",
        ),
        (
            '<pw:webhook name="finance" events="StepCompleted::"/>',
            "unknown_webhook_step",
        ),
        (
            '<pw:webhook name="finance" events="RunCompleted::write"/>',
            "invalid_webhook",
        ),
        (
            '<pw:webhook name="finance" events="StepCompleted::write StepCompleted::write"/>',
            "invalid_webhook",
        ),
        (
            '<pw:webhook name="finance" events="StepCompleted StepCompleted::write"/>',
            "invalid_webhook",
        ),
        (
            '<pw:webhook name="finance" events="StepCompleted::write StepCompleted"/>',
            "invalid_webhook",
        ),
        (
            '<pw:webhook name="finance" events="RunStarted" url="https://example.org/"/>',
            "unsupported_element",
        ),
    ],
)
def test_invalid_declarations_are_refused(extension: str, code: str) -> None:
    with pytest.raises(DefinitionError) as error:
        check_bundle(_bundle(extension))
    assert error.value.code == code


def test_declaration_on_a_task_is_refused() -> None:
    with pytest.raises(DefinitionError) as error:
        check_bundle(_bundle("", '<pw:webhook name="finance" events="RunStarted"/>'))
    assert error.value.code == "unsupported_extension"
