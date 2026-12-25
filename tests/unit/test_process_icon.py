"""Validate the icon a process declares in its bundle (ADR-0121)."""

from io import BytesIO
from zipfile import ZipFile

import pytest

from prozesswerk.processes.bpmn import DefinitionError
from prozesswerk.processes.checklist import check_bundle


def _bundle(extension: str) -> bytes:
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
    </extensionElements></userTask>
    <sequenceFlow id="b" sourceRef="write" targetRef="end"/>
    <endEvent id="end"/>
  </process>
</definitions>""".encode()
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", xml)
    return data.getvalue()


@pytest.mark.story("US-DES-11")
def test_process_with_an_icon_deploys() -> None:
    check_bundle(_bundle('<pw:icon name="clipboard-check"/>'))


@pytest.mark.story("US-DES-11")
def test_process_without_an_icon_deploys() -> None:
    check_bundle(_bundle(""))


@pytest.mark.story("US-DES-11")
@pytest.mark.parametrize(
    "extension",
    [
        '<pw:icon name="Clipboard"/>',
        '<pw:icon name="-clipboard"/>',
        '<pw:icon name="clipboard_check"/>',
        '<pw:icon name=""/>',
        "<pw:icon/>",
        '<pw:icon name="' + "a" * 64 + '"/>',
    ],
)
def test_malformed_icon_name_is_refused(extension: str) -> None:
    with pytest.raises(DefinitionError) as error:
        check_bundle(_bundle(extension))
    assert error.value.code == "invalid_icon"


@pytest.mark.story("US-DES-11")
def test_second_icon_is_refused() -> None:
    with pytest.raises(DefinitionError) as error:
        check_bundle(_bundle('<pw:icon name="a"/><pw:icon name="b"/>'))
    assert error.value.code == "unsupported_extension"
