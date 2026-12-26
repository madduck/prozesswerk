"""Read-only fields store their default, and refuse any other value (ADR-0125)."""

from io import BytesIO
from zipfile import ZipFile

import pytest
from sqlalchemy import create_engine
from sqlmodel import Session, select

from prozesswerk.db.runs import DataRecord, Run

from .test_kickoff import _Api, api  # noqa: F401

_PROCESS = """<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
             xmlns:pw="https://prozesswerk.example/ns" id="fixed-fields"
             targetNamespace="https://prozesswerk.example/examples">
  <process id="fixed_fields" name="Fixed fields" isExecutable="true">
    <extensionElements>
      <pw:participants>
        <pw:participant name="finance" group="Finance"/>
      </pw:participants>
      <pw:startRule kind="group" ref="finance"/>
    </extensionElements>
    <startEvent id="start">
      <extensionElements>
        <pw:startForm>{"type": "object", "properties": {
          "code": {"type": "string", "maxLength": 9, "default": "ABC",
                   "x-pw-read-only": true},
          "note": {"type": "string", "maxLength": 9, "x-pw-internal": true}}}
        </pw:startForm>
      </extensionElements>
    </startEvent>
    <sequenceFlow id="f0" sourceRef="start" targetRef="draft"/>
    <userTask id="draft" name="Draft">
      <extensionElements>
        <pw:actor source="starter"/>
        <pw:completion expr="one"/>
        <pw:form>{"type": "object", "properties": {
          "ref": {"type": "string", "maxLength": 9, "default": "REF-1",
                  "x-pw-read-only": true},
          "summary": {"type": "string", "maxLength": 20}}}</pw:form>
      </extensionElements>
    </userTask>
    <sequenceFlow id="f1" sourceRef="draft" targetRef="end"/>
    <endEvent id="end"/>
  </process>
</definitions>
"""


def _bundle(xml: str = _PROCESS) -> bytes:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("process.bpmn", xml)
    return data.getvalue()


def _bodies(client: _Api, kind: str) -> list[dict[str, object]]:
    """Read stored answers as the reader role, which may see data records."""
    reader = create_engine(
        client.engine.url.set(username="reader"), hide_parameters=True
    )
    try:
        with Session(reader) as db:
            return [
                record.body
                for record in db.exec(
                    select(DataRecord).where(DataRecord.kind == kind)
                ).all()
            ]
    finally:
        reader.dispose()


@pytest.mark.story("US-RUN-28")
def test_a_read_only_start_value_is_stored_as_its_default(
    api: _Api,  # noqa: F811
) -> None:
    """An absent or equal value is stored as the default, and another is refused."""
    api("jane", "POST", "definitions", upload=_bundle())
    definition = api("jane", "GET", "definitions?limit=1")["items"][0]["id"]
    refused = api(
        "ben",
        "POST",
        "runs",
        422,
        body={"definition_id": definition, "kickoff": {"code": "XYZ"}},
    )
    assert refused["fields"] == {"code": "read_only"}
    with Session(api.engine) as db:
        assert db.exec(select(Run)).all() == []

    api("ben", "POST", "runs", body={"definition_id": definition, "kickoff": {}})
    api(
        "ben",
        "POST",
        "runs",
        body={"definition_id": definition, "kickoff": {"code": "ABC", "note": "x"}},
    )
    assert _bodies(api, "kickoff") == [{"code": "ABC"}, {"code": "ABC", "note": "x"}]


@pytest.mark.story("US-RUN-28")
def test_a_read_only_task_value_is_stored_as_its_default(
    api: _Api,  # noqa: F811
) -> None:
    """A task submission without the field stores the default with the other answers."""
    api("jane", "POST", "definitions", upload=_bundle())
    definition = api("jane", "GET", "definitions?limit=1")["items"][0]["id"]
    run = api("ben", "POST", "runs", body={"definition_id": definition})["id"]
    (task,) = api("ben", "GET", f"tasks?run={run}")["items"]
    head = api("ben", "GET", f"runs/{run}")["head_seq"]
    refused = api(
        "ben",
        "POST",
        f"tasks/{task['id']}/submissions",
        422,
        body={"head_seq": head, "data": {"ref": "OTHER"}},
    )
    assert refused["fields"] == {"ref": "read_only"}
    api(
        "ben",
        "POST",
        f"tasks/{task['id']}/submissions",
        body={"head_seq": head, "data": {"summary": "done"}},
    )
    assert _bodies(api, "form_submission") == [{"ref": "REF-1", "summary": "done"}]
