"""Defaults fill the fields left out, and fix read-only ones (ADR-0126)."""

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
  <process id="fixed_fields" name="Fixed fields" isExecutable="true"
           pw:timeZone="Europe/Berlin">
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
          "day": {"type": "string", "format": "date", "maxLength": 10,
                  "x-pw-default-date": {"days_from_activation": 1}},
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
          "day": {"type": "string", "format": "date", "maxLength": 10,
                  "x-pw-default-date": {"days_from_activation": 2}},
          "status": {"type": "string", "maxLength": 9, "default": "open"},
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
def test_a_start_stores_defaults_and_refuses_another_fixed_value(
    api: _Api,  # noqa: F811
) -> None:
    """The stored date is the one that the form showed, unless it was cleared."""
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

    shown = api("ben", "GET", f"definitions/{definition}")["start_form"]["properties"]
    assert shown["code"]["x-pw-read-only"] is True
    assert shown["note"]["x-pw-internal"] is True
    day = shown["day"]["default"]
    for kickoff in ({}, {"code": "ABC", "day": None, "note": "x"}):
        api(
            "ben",
            "POST",
            "runs",
            body={"definition_id": definition, "kickoff": kickoff},
        )
    bodies = _bodies(api, "kickoff")
    assert len(bodies) == 2
    assert {"code": "ABC", "day": day} in bodies
    assert {"code": "ABC", "day": None, "note": "x"} in bodies


@pytest.mark.story("US-RUN-28")
@pytest.mark.parametrize("answer", [{}, {"day": None, "status": ""}])
def test_a_task_stores_defaults_unless_the_actor_cleared_them(
    api: _Api,  # noqa: F811
    answer: dict[str, object],
) -> None:
    """Fields left out store what the form showed, and cleared ones stay blank."""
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
        body={"head_seq": head, "data": {"summary": "done", **answer}},
    )
    day = task["form"]["properties"]["day"]["default"]
    assert _bodies(api, "form_submission") == [
        {"ref": "REF-1", "day": day, "status": "open", "summary": "done"} | answer
    ]
