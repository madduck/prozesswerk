"""One start form, two requests and one activation (ADR-0113)."""

import json
from datetime import timedelta

import pytest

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
