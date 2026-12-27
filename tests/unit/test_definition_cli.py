"""Exercise definition commands over HTTP without a database."""

import json
from hashlib import sha256
from pathlib import Path
from uuid import UUID

import httpx2
import pytest
from typer.testing import CliRunner

from prozesswerk.cli import app, client

SERVER = "https://example.org/"
ID = "00000000-0000-4000-8000-000000000001"
VIEW = {
    "id": ID,
    "name": "checklist",
    "version": 1,
    "bundle_hash": "a" * 64,
    "start_kind": "group",
    "start_ref": "Editors",
    "participants": {"reviewer": "person"},
    "start_form": None,
    "icon": None,
    "time_zone": None,
    "candidates": {"responsible": [{"id": ID, "display_name": "Emily"}]},
    "unbound_webhooks": None,
}
PAGE = {"items": [VIEW], "next_cursor": ID}


@pytest.fixture
def requests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[httpx2.Request]:
    """Record authenticated requests after a simulated refresh."""
    calls: list[httpx2.Request] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/v1/auth/refresh":
            return httpx2.Response(
                200, json={"access_token": "access", "refresh_token": "new"}
            )
        assert request.headers["Authorization"] == "Bearer access"
        calls.append(request)
        listing = request.method == "GET" and request.url.path == "/api/v1/definitions"
        return httpx2.Response(200, json=PAGE if listing else VIEW)

    monkeypatch.setenv("PROZESSWERK_SERVER", SERVER)
    monkeypatch.setattr(client, "user_config_path", lambda _: tmp_path)
    monkeypatch.setattr(client, "user_state_path", lambda _: tmp_path)
    token = tmp_path / (sha256(SERVER.encode()).hexdigest() + ".token")
    token.touch(mode=0o600)
    token.write_text("refresh")
    monkeypatch.setattr(
        client,
        "AsyncClient",
        lambda **kwargs: httpx2.AsyncClient(
            transport=httpx2.MockTransport(respond), **kwargs
        ),
    )
    return calls


@pytest.mark.parametrize("args", [[], ["--idempotency-key", ID]])
def test_deploy(
    tmp_path: Path, requests: list[httpx2.Request], args: list[str]
) -> None:
    bundle = tmp_path / "bundle.zip"
    data = b"PK" + bytes(5 * 1024 * 1024 - 2)
    bundle.write_bytes(data)
    result = CliRunner().invoke(
        app, ["definitions", "deploy", str(bundle), *args], catch_exceptions=False
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == VIEW
    (request,) = requests
    assert request.method == "POST"
    assert request.url.path == "/api/v1/definitions"
    assert not request.url.params
    assert request.content == data
    assert request.headers["Content-Type"] == "application/zip"
    key = UUID(request.headers["Idempotency-Key"])
    if args:
        assert str(key) == ID
    else:
        assert key.version == 4


def test_deploy_bpmn_file(tmp_path: Path, requests: list[httpx2.Request]) -> None:
    process = tmp_path / "draft.bpmn"
    process.write_bytes(b"<definitions/>")
    result = CliRunner().invoke(
        app, ["definitions", "deploy", str(process)], catch_exceptions=False
    )
    assert result.exit_code == 0, result.output
    (request,) = requests
    assert request.content == b"<definitions/>"
    assert request.headers["Content-Type"] == "application/bpmn+xml"


@pytest.mark.parametrize(
    "args, params",
    [
        ([], {"limit": "50"}),
        (["--limit", "2", "--cursor", ID], {"limit": "2", "cursor": ID}),
        (["--startable"], {"limit": "50", "startable": "true"}),
    ],
)
def test_list(
    requests: list[httpx2.Request], args: list[str], params: dict[str, str]
) -> None:
    result = CliRunner().invoke(
        app, ["definitions", "list", *args], catch_exceptions=False
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == PAGE
    (request,) = requests
    assert request.method == "GET"
    assert request.url.path == "/api/v1/definitions"
    assert dict(request.url.params) == params


def test_show(requests: list[httpx2.Request]) -> None:
    result = CliRunner().invoke(
        app, ["definitions", "show", ID], catch_exceptions=False
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == VIEW
    (request,) = requests
    assert request.method == "GET"
    assert request.url.path == f"/api/v1/definitions/{ID}"


def test_oversized_bundle(tmp_path: Path, requests: list[httpx2.Request]) -> None:
    bundle = tmp_path / "large.zip"
    with bundle.open("wb") as stream:
        stream.truncate(5 * 1024 * 1024 + 1)
    result = CliRunner().invoke(
        app,
        ["definitions", "deploy", str(bundle)],
        catch_exceptions=False,
    )
    assert result.exit_code == 2
    assert "5 MiB" in result.stderr
    assert not requests


def test_missing_bundle(tmp_path: Path, requests: list[httpx2.Request]) -> None:
    result = CliRunner().invoke(
        app,
        ["definitions", "deploy", str(tmp_path / "missing.zip")],
        catch_exceptions=False,
    )
    assert result.exit_code == 2
    assert "Cannot read the bundle" in result.stderr
    assert not requests


def test_archive_names_the_process(requests: list[httpx2.Request]) -> None:
    result = CliRunner().invoke(
        app, ["definitions", "archive", "Leave / holiday"], catch_exceptions=False
    )
    assert (result.exit_code, result.stdout) == (0, "")
    (request,) = requests
    assert (request.method, request.url.path) == ("POST", "/api/v1/definitions/archive")
    assert json.loads(request.content) == {"name": "Leave / holiday"}


def test_archive_refuses_a_name_that_cannot_exist(
    requests: list[httpx2.Request],
) -> None:
    result = CliRunner().invoke(app, ["definitions", "archive", "a\x00b"])
    assert result.exit_code == 2
    assert requests == []


def test_list_archived(requests: list[httpx2.Request]) -> None:
    result = CliRunner().invoke(
        app, ["definitions", "list", "--archived"], catch_exceptions=False
    )
    assert result.exit_code == 0, result.output
    (request,) = requests
    assert dict(request.url.params) == {"limit": "50", "archived": "true"}
