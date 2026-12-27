"""One start form, two requests and one activation (ADR-0113)."""

import json
from datetime import timedelta

import pytest
from sqlmodel import Session, select

from prozesswerk.db.identity import Group, GroupMembership, Source
from prozesswerk.db.runs import Activation

from . import test_kickoff as kickoff

api = kickoff.api


@pytest.mark.story("US-DES-02")
def test_dates_stay_with_the_activation(
    api: kickoff._Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The start date moves on the next request, but the actor's date stays put."""
    field = {
        "type": "string",
        "format": "date",
        "maxLength": 10,
        "x-pw-default-date": {"days_from_activation": 2},
    }
    xml = kickoff._EXAMPLE.replace("<process ", '<process pw:timeZone="UTC" ').replace(
        '{"type": "string", "maxLength": 4096}', json.dumps(field), 1
    )
    monkeypatch.setattr(kickoff, "_EXAMPLE", xml)
    bundle = kickoff._bundle(
        form={"type": "object", "properties": {"day": field}}, variant="dates"
    )
    definition = api("jane", "POST", "definitions", upload=bundle)
    assert definition["start_form"]["properties"]["day"]["default"] == "2026-12-17"
    key = definition["id"]
    api("jane", "POST", "runs", body={"definition_id": key})
    monkeypatch.setattr(kickoff, "NOW", kickoff.NOW + timedelta(days=1))
    latest = api("jane", "GET", f"definitions/{key}")
    assert latest["start_form"]["properties"]["day"]["default"] == "2026-12-18"
    assert (
        api("jane", "GET", "definitions")["items"][0]["start_form"]
        == latest["start_form"]
    )
    (task,) = api("jane", "GET", "tasks")["items"]
    assert task["form"]["properties"]["summary"]["default"] == "2026-12-17"
    assert api("jane", "GET", f"tasks/{task['id']}")["form"] == task["form"]


@pytest.mark.story("US-AUD-02")
def test_replay_agrees_with_suggested_dates(
    api: kickoff._Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dates follow from the definition and the moment the step opened."""
    field = {
        "type": "string",
        "format": "date",
        "maxLength": 10,
        "x-pw-default-date": {"days_from_activation": 2},
    }
    xml = kickoff._EXAMPLE.replace("<process ", '<process pw:timeZone="UTC" ').replace(
        '{"type": "string", "maxLength": 4096}', json.dumps(field), 1
    )
    monkeypatch.setattr(kickoff, "_EXAMPLE", xml)
    with Session(api.engine) as db, db.begin():
        admins = db.exec(select(Group).where(Group.name == "Administrators")).one()
        db.add(
            GroupMembership(
                user_id=api.users["alice"].id, group_id=admins.id, source=Source.local
            )
        )
    bundle = kickoff._bundle(form={"type": "object"}, variant="replayed")
    definition = api("jane", "POST", "definitions", upload=bundle)
    run = api("jane", "POST", "runs", body={"definition_id": definition["id"]})["id"]
    assert api("alice", "GET", f"runs/{run}/replay")["mismatches"] == []
    with Session(api.engine) as db, db.begin():
        db.exec(select(Activation)).one().date_defaults = {"summary": "2030-01-01"}
    assert api("alice", "GET", f"runs/{run}/replay")["mismatches"] == ["activations"]


@pytest.mark.story("US-DES-02")
def test_a_time_comes_with_the_zone_it_is_in(
    api: kickoff._Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Readers learn the zone, and a date rule with a time makes one default."""
    field = {
        "type": "string",
        "format": "date-time-local",
        "maxLength": 16,
        "x-pw-default-date": {"days_from_activation": 2},
        "x-pw-default-time": "09:30",
    }
    plain = api("jane", "POST", "definitions", upload=kickoff._bundle(variant="plain"))
    assert plain["time_zone"] is None
    xml = kickoff._EXAMPLE.replace(
        "<process ", '<process pw:timeZone="Europe/Berlin" '
    ).replace('{"type": "string", "maxLength": 4096}', json.dumps(field), 1)
    monkeypatch.setattr(kickoff, "_EXAMPLE", xml)
    bundle = kickoff._bundle(
        form={"type": "object", "properties": {"at": field}}, variant="times"
    )
    definition = api("jane", "POST", "definitions", upload=bundle)
    assert definition["time_zone"] == "Europe/Berlin"
    assert definition["start_form"]["properties"]["at"]["default"] == "2026-12-17T09:30"
    refused = api(
        "jane",
        "POST",
        "runs",
        422,
        body={"definition_id": definition["id"], "kickoff": {"at": "2026-12-17"}},
    )
    assert refused["fields"] == {"at": "format"}
    api("jane", "POST", "runs", body={"definition_id": definition["id"]})
    (task,) = api("jane", "GET", "tasks")["items"]
    assert task["time_zone"] == "Europe/Berlin"
    assert task["form"]["properties"]["summary"]["default"] == "2026-12-17T09:30"
