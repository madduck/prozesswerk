"""Exercise run and task commands over mock HTTP."""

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
KEY = "00000000-0000-4000-8000-000000000002"
RUN = {
    "id": ID,
    "definition_id": ID,
    "starter_id": ID,
    "status": "running",
    "head_seq": 3,
    "started_at": "2026-01-01T00:00:00Z",
    "completed_at": None,
    "active_steps": [
        {
            "id": "check",
            "name": "Review",
            "waiting_on": [{"id": ID, "display_name": "Jane"}],
        }
    ],
}
TASK = {
    "id": ID,
    "run_id": ID,
    "activation_id": ID,
    "step_id": "check",
    "step_name": "Review",
    "action_label": "Finish review",
    "done_label": "Reviewed",
    "status": "waiting",
    "head_seq": 3,
    "form": None,
}


@pytest.mark.parametrize(
    "args, url, body, reply",
    [
        (["runs", "start", ID], "runs", {"definition_id": ID}, RUN),
        (
            ["runs", "list", "--limit", "2", "--cursor", ID],
            f"runs?limit=2&cursor={ID}",
            None,
            {"items": [RUN], "next_cursor": ID},
        ),
        (["runs", "show", ID], f"runs/{ID}", None, RUN),
        (
            ["runs", "events", ID],
            f"runs/{ID}/events?after_seq=0&limit=50",
            None,
            {"items": [], "next_seq": None},
        ),
        (
            ["tasks", "list"],
            "tasks?limit=50",
            None,
            {"items": [TASK], "next_cursor": None},
        ),
        (
            ["tasks", "list", "--run", ID],
            f"tasks?limit=50&run={ID}",
            None,
            {"items": [TASK], "next_cursor": None},
        ),
        (["tasks", "show", ID], f"tasks/{ID}", None, TASK),
        (
            ["tasks", "submit", ID, "--head-seq", "3"],
            f"tasks/{ID}/submissions",
            {"head_seq": 3, "data": {}},
            RUN,
        ),
        (
            [
                "tasks",
                "submit",
                ID,
                "--head-seq",
                "3",
                "--data",
                '{"ok":true}',
                "--idempotency-key",
                KEY,
            ],
            f"tasks/{ID}/submissions",
            {"head_seq": 3, "data": {"ok": True}},
            RUN,
        ),
        (["runs", "show", ID], f"runs/{ID}", None, None),
    ],
)
def test_command(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    args: list[str],
    url: str,
    body: dict[str, object] | None,
    reply: dict[str, object] | None,
) -> None:
    calls: list[httpx2.Request] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/v1/auth/refresh":
            return httpx2.Response(
                200, json={"access_token": "access", "refresh_token": "new"}
            )
        calls.append(request)
        return httpx2.Response(200, json=reply or {})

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
    result = CliRunner().invoke(app, args, catch_exceptions=False)
    assert result.exit_code == (1 if reply is None else 0), result.output
    if reply is None:
        assert not result.stdout
    else:
        assert json.loads(result.stdout) == reply
    (request,) = calls
    assert request.headers["Authorization"] == "Bearer access"
    assert request.url == httpx2.URL(SERVER + "api/v1/" + url)
    assert request.method == ("GET" if body is None else "POST")
    if body is not None:
        assert json.loads(request.content) == body
        key = UUID(request.headers["Idempotency-Key"])
        if "--idempotency-key" in args:
            assert str(key) == KEY
        else:
            assert key.version == 4


@pytest.mark.parametrize("data", ["{", "[]", "null"])
def test_invalid_data(data: str) -> None:
    result = CliRunner().invoke(
        app, ["tasks", "submit", ID, "--head-seq", "3", "--data", data]
    )
    assert result.exit_code == 2
    assert "JSON" in result.stderr
