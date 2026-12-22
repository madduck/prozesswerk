"""Check the finance approval example against the checklist validator."""

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from prozesswerk.processes.checklist import check_bundle
from prozesswerk.processes.forms import form_errors

_EXAMPLE = Path("examples/finance-approval/bundle/process.bpmn")


def _archive() -> bytes:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.write(_EXAMPLE, "process.bpmn")
    return data.getvalue()


def test_finance_approval_passes_the_checklist_validator() -> None:
    """The bundle deploys: a Finance start rule, a naming step and a URL step."""
    result = check_bundle(_archive())
    assert result.key == "finance_approval"
    assert result.participants["finance"].kind == "group"
    assert result.participants["finance"].ref == "Finance"
    assert set(result.forms) == {"name_people", "submit_link"}


def test_naming_form_needs_a_lead_and_at_most_ten_people() -> None:
    """Membership is checked at submission (ADR-0092); the form checks the shape."""
    schema = check_bundle(_archive()).forms["name_people"]
    member = "0195f0a0-0000-7000-8000-000000000001"
    crowd = [f"{number:036d}" for number in range(11)]
    assert form_errors(schema, {"people": [member], "lead": member}) == {}
    assert form_errors(schema, {"people": [member]}) == {"lead": "required"}
    assert form_errors(schema, {"people": crowd, "lead": member}) == {
        "people": "maxItems"
    }


@pytest.mark.parametrize(
    "url",
    ["https://example.org/doc/1", "https://example.org", "https://example.org/a?b=c#d"],
)
def test_url_field_accepts_https_links(url: str) -> None:
    """An https link with a host passes the form."""
    schema = check_bundle(_archive()).forms["submit_link"]
    assert form_errors(schema, {"url": url}) == {}


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "http://example.org/",
        "https://user:secret@example.org/",
        "https://",
        "https://example.org/a b",
        "https://example.org/\x01",
    ],
)
def test_url_field_refuses_other_links(url: str) -> None:
    """Other schemes, userinfo, a missing host and control characters fail."""
    schema = check_bundle(_archive()).forms["submit_link"]
    assert form_errors(schema, {"url": url}) == {"url": "pattern"}
