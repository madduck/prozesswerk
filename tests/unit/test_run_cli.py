"""Exercise run and task commands over mock HTTP."""

import fcntl
import json
import os
import threading
from hashlib import sha256
from pathlib import Path
from uuid import UUID

import httpx2
import pytest
from typer.testing import CliRunner
from websockets.sync.server import ServerConnection, serve

from prozesswerk.cli import app, client

SERVER = "https://example.org/"
ID = "00000000-0000-4000-8000-000000000001"
KEY = "00000000-0000-4000-8000-000000000002"
RUN = {
    "id": ID,
    "definition_id": ID,
    "starter_id": ID,
    "name": None,
    "status": "running",
    "head_seq": 3,
    "started_at": "2026-01-01T00:00:00Z",
    "completed_at": None,
    "active_steps": [
        {
            "id": "check",
            "name": "Review",
            "deadline_at": None,
            "waiting_on": [{"id": ID, "display_name": "Jane"}],
        }
    ],
    "results": [],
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
    "time_zone": None,
    "inputs": [{"step": "draft", "field": "summary"}],
    "returned": None,
    "previous": None,
    "candidates": {},
    "deadline_at": None,
    "can_block": False,
    "can_abstain": False,
    "next_escalation": None,
    "handed_over": False,
    "unapproved": None,
}


@pytest.mark.parametrize(
    "data", ["[1]", "{", '{"note": "a\\u0000b"}', '{"note": "\\ud800"}', '{"n": NaN}']
)
def test_start_rejects_malformed_kickoff(data: str) -> None:
    """Refuse kickoff text that is not a storable JSON object, before any request."""
    result = CliRunner().invoke(app, ["runs", "start", ID, "--data", data])
    assert result.exit_code == 2, result.output


@pytest.mark.parametrize(
    "args, url, body, reply",
    [
        (
            ["runs", "start", ID],
            "runs",
            {"definition_id": ID, "kickoff": {}, "name": None},
            RUN,
        ),
        (
            ["runs", "start", ID, "--data", '{"note":"x"}'],
            "runs",
            {"definition_id": ID, "kickoff": {"note": "x"}, "name": None},
            RUN,
        ),
        (
            ["runs", "list", "--limit", "2", "--cursor", ID],
            f"runs?limit=2&cursor={ID}",
            None,
            {"items": [RUN], "next_cursor": ID},
        ),
        (
            ["runs", "list", "--team", "Editors"],
            "runs?limit=50&team=Editors",
            None,
            {"items": [RUN], "next_cursor": None},
        ),
        (
            ["runs", "rename", ID, "Q1 budget"],
            f"runs/{ID}/name",
            {"name": "Q1 budget"},
            RUN,
        ),
        (
            ["runs", "start", ID, "--name", "Q1 budget"],
            "runs",
            {"definition_id": ID, "kickoff": {}, "name": "Q1 budget"},
            RUN,
        ),
        (
            ["runs", "cancel", ID, "--reason", "Superseded"],
            f"runs/{ID}/cancel",
            {"reason": "Superseded"},
            RUN,
        ),
        (
            ["runs", "cancel", ID, "--reason", "Superseded", "--idempotency-key", KEY],
            f"runs/{ID}/cancel",
            {"reason": "Superseded"},
            RUN,
        ),
        (
            ["runs", "revert", ID, "draft", "--reason", "Wrong", "--head-seq", "4"],
            f"runs/{ID}/revert",
            {"target_step": "draft", "reason": "Wrong", "head_seq": 4},
            RUN,
        ),
        (
            ["runs", "undo-revert", ID, "--head-seq", "5"],
            f"runs/{ID}/revert/undo",
            {"head_seq": 5, "reason": None},
            RUN,
        ),
        (
            ["runs", "list", "--status", "running", "--status", "cancelled"],
            "runs?limit=50&status=running&status=cancelled",
            None,
            {"items": [RUN], "next_cursor": None},
        ),
        (
            ["runs", "list", "--archived"],
            "runs?limit=50&archived=true",
            None,
            {"items": [RUN], "next_cursor": None},
        ),
        (["runs", "show", ID], f"runs/{ID}", None, RUN),
        (
            ["runs", "events", ID],
            f"runs/{ID}/events?after_seq=0&limit=50",
            None,
            {"items": [], "next_seq": None},
        ),
        (
            ["runs", "activations", ID],
            f"runs/{ID}/activations",
            None,
            {"items": [], "upcoming": [], "reverts": [], "head_seq": 1},
        ),
        (
            ["runs", "tasks", ID],
            f"runs/{ID}/tasks?limit=50",
            None,
            {"items": [], "next_cursor": None},
        ),
        (
            ["runs", "tasks", ID, "--limit", "2", "--cursor", ID],
            f"runs/{ID}/tasks?limit=2&cursor={ID}",
            None,
            {"items": [], "next_cursor": None},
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
            {"head_seq": 3, "choice": "count", "data": {}, "reason": None},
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
            {"head_seq": 3, "choice": "count", "data": {"ok": True}, "reason": None},
            RUN,
        ),
        (
            ["tasks", "submit", ID, "--head-seq", "3"]
            + ["--choice", "veto", "--reason", "Wrong"],
            f"tasks/{ID}/submissions",
            {"head_seq": 3, "choice": "veto", "data": {}, "reason": "Wrong"},
            RUN,
        ),
        (
            ["activations", "list"],
            "activations?limit=50",
            None,
            {"items": [], "next_cursor": None},
        ),
        (
            ["activations", "close", ID, "--head-seq", "3"],
            f"activations/{ID}/close",
            {"head_seq": 3},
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


@pytest.mark.parametrize("reason", ["", "   "])
def test_cancel_rejects_blank_reason(reason: str) -> None:
    """Refuse a blank reason before any request is sent."""
    result = CliRunner().invoke(app, ["runs", "cancel", ID, "--reason", reason])
    assert result.exit_code == 2, result.output


@pytest.mark.parametrize("command", [["revert", ID, "draft"], ["undo-revert", ID]])
def test_reverts_reject_a_blank_reason(command: list[str]) -> None:
    """Refuse a blank reason before any request is sent."""
    options = ["--head-seq", "4", "--reason", " "]
    result = CliRunner().invoke(app, ["runs", *command, *options])
    assert result.exit_code == 2, result.output


@pytest.mark.parametrize("name", ["", "   ", "x" * 121])
def test_rename_rejects_names_the_engine_refuses(name: str) -> None:
    """Refuse a blank or too long name before any request is sent."""
    result = CliRunner().invoke(app, ["runs", "rename", ID, name])
    assert result.exit_code == 2, result.output


@pytest.mark.parametrize("data", ["{", "[]", "null"])
def test_invalid_data(data: str) -> None:
    result = CliRunner().invoke(
        app, ["tasks", "submit", ID, "--head-seq", "3", "--data", data]
    )
    assert result.exit_code == 2
    assert "JSON" in result.stderr


def test_watch_refreshes_and_reconnects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tokens = iter(["first", "second", "third"])
    seen: list[str] = []
    notice = {"run_id": ID, "head_seq": 3}

    def respond(request: httpx2.Request) -> httpx2.Response:
        token = next(tokens)
        return httpx2.Response(200, json={"access_token": token, "refresh_token": "r"})

    def handler(ws: ServerConnection) -> None:
        seen.append(ws.request.headers["Authorization"])
        # The CLI must not hold the credential lock while it watches.
        directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(directory)
        ws.send(json.dumps(notice))
        ws.close(code={1: 4401, 2: 1012}.get(len(seen), 1011))

    with serve(handler, "127.0.0.1", 0) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            origin = f"http://localhost:{server.socket.getsockname()[1]}/"
            monkeypatch.setenv("PROZESSWERK_SERVER", origin)
            monkeypatch.setattr(client, "user_config_path", lambda _: tmp_path)
            monkeypatch.setattr(client, "user_state_path", lambda _: tmp_path)
            token = tmp_path / (sha256(origin.encode()).hexdigest() + ".token")
            token.touch(mode=0o600)
            token.write_text("refresh")
            monkeypatch.setattr(
                client,
                "AsyncClient",
                lambda **kwargs: httpx2.AsyncClient(
                    transport=httpx2.MockTransport(respond), **kwargs
                ),
            )
            result = CliRunner().invoke(app, ["runs", "watch"])
        finally:
            server.shutdown()
            thread.join()
    assert seen == ["Bearer first", "Bearer second", "Bearer third"]
    assert [json.loads(line) for line in result.stdout.splitlines()] == [notice] * 3
    # Any other close code ends the command with an error.
    assert result.exit_code == 1 and "1011" in result.stderr


def test_archive_posts_without_a_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Archive sends a retry key and no body, and prints the archived run."""
    calls: list[httpx2.Request] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/v1/auth/refresh":
            return httpx2.Response(
                200, json={"access_token": "access", "refresh_token": "new"}
            )
        calls.append(request)
        return httpx2.Response(200, json={**RUN, "status": "archived"})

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
    result = CliRunner().invoke(app, ["runs", "archive", ID], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "archived"
    (request,) = calls
    assert request.method == "POST"
    assert request.url == httpx2.URL(SERVER + f"api/v1/runs/{ID}/archive")
    assert request.content == b""
    assert UUID(request.headers["Idempotency-Key"]).version == 4
