"""Exercise the webhook commands over HTTP without a database."""

import json
from hashlib import sha256
from pathlib import Path
from unittest.mock import AsyncMock

import httpx2
import pytest
from click.testing import Result
from typer.testing import CliRunner

from prozesswerk.api.problems import problem_type
from prozesswerk.cli import app, client

SERVER = "https://example.org/"
PAGE = {
    "items": [],
    "next_cursor": "Draft/finance",
}
VIEW = {
    "description": "Ledger",
    "url": "https://example.org/hook",
    "process": "Draft",
    "bearer": {"value": None},
    "headers": [
        {"name": "x-key", "value": None, "secret": True},
        {"name": "x-team", "value": "books", "secret": False},
    ],
    "query": [{"name": "code", "value": None, "secret": True}],
    "name": "finance",
    "used_by": ["Draft"],
}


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
        if request.url.path.startswith("/api/v1/webhooks/missing"):
            return httpx2.Response(
                422,
                json={
                    "type": problem_type("webhook_secret_required"),
                    "title": "Unprocessable",
                    "status": 422,
                    "field": "x-key",
                },
            )
        if request.method == "DELETE":
            return httpx2.Response(204)
        if request.url.path.startswith("/api/v1/webhooks/"):
            return httpx2.Response(200, json=VIEW)
        return httpx2.Response(200, json=PAGE)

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


def _run(*args: str, prompts: str = "") -> Result:
    return CliRunner().invoke(
        app, ["webhooks", *args], input=prompts, catch_exceptions=False
    )


@pytest.mark.parametrize(
    ("command", "path"),
    [("list", "webhooks"), ("declared", "webhook-declarations")],
)
@pytest.mark.parametrize(
    ("args", "params"),
    [
        ([], {"limit": "50"}),
        (
            ["--limit", "2", "--cursor", "Draft/finance"],
            {"limit": "2", "cursor": "Draft/finance"},
        ),
    ],
)
def test_lists(
    requests: list[httpx2.Request],
    command: str,
    path: str,
    args: list[str],
    params: dict[str, str],
) -> None:
    result = _run(command, *args)
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == PAGE
    (request,) = requests
    assert (request.method, request.url.path) == ("GET", f"/api/v1/{path}")
    assert dict(request.url.params) == params


def test_create_prompts_for_secrets_and_keeps_them_off_the_screen(
    requests: list[httpx2.Request],
) -> None:
    result = _run(
        "create",
        "finance",
        "--url",
        "https://example.org/hook",
        "--only-for",
        "Draft",
        "--bearer",
        "--header",
        "X-Team=a=b",
        "--secret-header",
        "X-Key",
        "--secret-query",
        "code",
        prompts="token-1\nkey-1\ncode-1\n",
    )
    assert result.exit_code == 0, result.output
    for secret in ("token-1", "key-1", "code-1"):
        assert secret not in result.output
    (request,) = requests
    assert (request.method, request.url.path) == ("PUT", "/api/v1/webhooks/finance")
    assert dict(request.url.params) == {"create": "true"}
    assert json.loads(request.content) == {
        "url": "https://example.org/hook",
        "description": "",
        "process": "Draft",
        "bearer": {"value": "token-1"},
        "headers": [
            {"name": "x-team", "value": "a=b", "secret": False},
            {"name": "x-key", "value": "key-1", "secret": True},
        ],
        "query": [{"name": "code", "value": "code-1", "secret": True}],
    }


@pytest.mark.parametrize(
    ("args", "prompts", "changes"),
    [
        ([], "", {}),
        (["--description", "Books"], "", {"description": "Books"}),
        (["--url", "https://example.org/b"], "", {"url": "https://example.org/b"}),
        (["--shared"], "", {"process": None}),
        (["--only-for", "Other"], "", {"process": "Other"}),
        (["--no-bearer"], "", {"bearer": None}),
        (["--bearer"], "token-2\n", {"bearer": {"value": "token-2"}}),
        (
            ["--remove-header", "X-Key", "--header", "x-team=new"],
            "",
            {"headers": [{"name": "x-team", "value": "new", "secret": False}]},
        ),
        (["--remove-query", "code"], "", {"query": []}),
    ],
)
def test_change_keeps_every_other_setting(
    requests: list[httpx2.Request],
    args: list[str],
    prompts: str,
    changes: dict[str, object],
) -> None:
    result = _run("change", "finance", *args, prompts=prompts)
    assert result.exit_code == 0, result.output
    read, write = requests
    assert (read.method, write.method) == ("GET", "PUT")
    assert not write.url.query
    kept = {k: v for k, v in VIEW.items() if k not in ("name", "used_by")}
    assert json.loads(write.content) == kept | changes


@pytest.mark.parametrize(
    "args",
    [
        ["--shared", "--only-for", "Draft"],
        ["--bearer", "--no-bearer"],
        ["--header", "no-separator"],
    ],
)
def test_contradictory_or_malformed_options_send_nothing(
    requests: list[httpx2.Request], args: list[str]
) -> None:
    assert _run("change", "finance", *args).exit_code == 2
    assert requests == []


def test_show_and_delete(requests: list[httpx2.Request]) -> None:
    shown = _run("show", "finance")
    assert json.loads(shown.stdout) == VIEW
    assert _run("delete", "finance").exit_code == 0
    assert [(r.method, r.url.path) for r in requests] == [
        ("GET", "/api/v1/webhooks/finance"),
        ("DELETE", "/api/v1/webhooks/finance"),
    ]


@pytest.mark.parametrize("problem", [None, {"type": "about:blank"}])
def test_other_refusals_name_the_status_only(
    requests: list[httpx2.Request],
    monkeypatch: pytest.MonkeyPatch,
    problem: dict[str, str] | None,
) -> None:
    body = {"json": problem | {"title": "x", "status": 500}} if problem else {}
    monkeypatch.setattr(
        httpx2.AsyncClient,
        "delete",
        AsyncMock(
            return_value=httpx2.Response(
                500, request=httpx2.Request("DELETE", SERVER), **body
            )
        ),
    )
    result = _run("delete", "finance")
    assert result.exit_code == 1
    assert "answered HTTP 500" in result.stderr and "Reason" not in result.stderr


def test_refusal_names_the_reason(requests: list[httpx2.Request]) -> None:
    result = _run("delete", "missing")
    assert result.exit_code == 1
    assert "Reason: webhook_secret_required x-key." in result.stderr
