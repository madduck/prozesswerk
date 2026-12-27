"""Exercise the installed command tree against FastAPI over HTTP."""

import io
import json
import logging
import socket
import sys
from hashlib import sha256
from pathlib import Path
from stat import S_IMODE
from unittest.mock import patch
from zipfile import ZipFile

import httpx2
import jwt
import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select
from typer.testing import CliRunner

from prozesswerk.api.problems import problem_type
from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.auth.sessions import issue_local
from prozesswerk.cli import _configure_logging, app, client
from prozesswerk.db.identity import Group, GroupMembership, Source, User
from prozesswerk.db.sessions import LoginSession

from .test_administration_api import ADMIN_ROUTES
from .test_api import CREDS, NOW, SESSIONS, _transport
from .test_device import DeviceIssuer

DRAFT = b"""<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"
  xmlns:pw="https://prozesswerk.example/ns">
  <process id="draft" name="Draft">
    <extensionElements>
      <pw:participants><pw:participant name="author" person="jane"/></pw:participants>
      <pw:startRule kind="person" ref="author"/><pw:webhook name="finance" events="RunStarted"/>
    </extensionElements>
    <startEvent id="start"/>
    <sequenceFlow id="a" sourceRef="start" targetRef="write"/>
    <userTask id="write"><extensionElements>
      <pw:actor source="participant" ref="author"/>
    </extensionElements></userTask>
    <sequenceFlow id="b" sourceRef="write" targetRef="end"/>
    <endEvent id="end"/>
  </process>
</definitions>"""


@pytest.mark.story("US-OPS-01")
def test_t14_cli_covers_api_and_rotates(
    app_database: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Session(app_database) as db, db.begin():
        uid = bootstrap(db, "jane", CREDS["password"], at=NOW)
        target = User(display_name="Joe")
        db.add(target)
        db.flush()
        target_id = target.id
        issue_local(db, SESSIONS, target_id, at=NOW)
    issuer = DeviceIssuer()
    transport = issuer.app_transport(app_database)
    factory = httpx2.AsyncClient
    calls = set()
    resource_ids: set[str] = set()

    async def record(request: httpx2.Request) -> None:
        path = request.url.path.replace(str(target_id), "{user_id}")
        for resource_id in resource_ids:
            path = path.replace(resource_id, "{id}")
        if path.startswith("/api/v1/webhooks/"):
            path = "/api/v1/webhooks/{name}"
        if path.startswith("/api/v1/auth/me/preferences/"):
            path = "/api/v1/auth/me/preferences/{client}"
        calls.add((request.method.lower(), path))
        assert request.url.host == "example.org"
        if request.method == "GET" and request.url.path in {
            "/api/v1/system-events",
            "/api/v1/definitions",
            "/api/v1/runs",
            "/api/v1/tasks",
            "/api/v1/webhooks",
            "/api/v1/webhook-declarations",
            "/api/v1/activations",
        }:
            assert set(request.url.params) <= {"limit", "cursor"}
        elif path == "/api/v1/webhooks/{name}":
            assert set(request.url.params) <= {"create"}
        elif path == "/api/v1/runs/{id}/events":
            assert set(request.url.params) <= {"limit", "after_seq"}
        elif path == "/api/v1/runs/{id}/tasks":
            assert set(request.url.params) <= {"limit", "cursor"}
        elif path == "/api/v1/directory":
            assert set(request.url.params) <= {"include_inactive"}
        else:
            assert not request.url.query

    monkeypatch.setattr(
        client,
        "AsyncClient",
        lambda **kwargs: factory(
            transport=transport, event_hooks={"request": [record]}, **kwargs
        ),
    )
    monkeypatch.setattr(client, "user_state_path", lambda _: tmp_path / "state")
    monkeypatch.setattr(client, "user_config_path", lambda _: tmp_path)
    (tmp_path / "config.toml").write_text('server = "https://example.org"')
    monkeypatch.delenv("PROZESSWERK_SERVER", raising=False)
    runner = CliRunner()
    failed = runner.invoke(
        app,
        ["auth", "login", "--local", "jane"],
        input="wrong\n",
        catch_exceptions=False,
    )
    assert failed.exit_code == 1
    assert "wrong" not in failed.output
    logged = runner.invoke(
        app,
        ["auth", "login", "--local", "jane"],
        input=CREDS["password"] + "\n",
        catch_exceptions=False,
    )
    assert logged.exit_code == 0, logged.output
    assert CREDS["password"] not in logged.output
    (token_file,) = (tmp_path / "state").glob("*.token")
    assert S_IMODE(token_file.stat().st_mode) == 0o600
    first = token_file.read_text()
    assert len(first) == 43
    assert first not in logged.output
    token_file.chmod(0o644)
    assert runner.invoke(app, ["auth", "whoami"], catch_exceptions=False).exit_code == 1
    assert token_file.read_text() == first
    token_file.chmod(0o600)
    monkeypatch.setenv("PROZESSWERK_SERVER", "https://other.example.org")
    assert runner.invoke(app, ["auth", "whoami"], catch_exceptions=False).exit_code == 1
    result = runner.invoke(
        app,
        ["auth", "whoami", "--server", "https://example.org"],
        catch_exceptions=False,
    )
    assert result.exit_code == 0, result.output
    assert str(uid) in result.stdout
    assert "Administrators" in result.stdout
    assert token_file.read_text() != first
    assert S_IMODE(token_file.stat().st_mode) == 0o600
    monkeypatch.setenv("PROZESSWERK_SERVER", "https://example.org/")
    revoked = runner.invoke(
        app,
        ["sessions", "revoke", str(target_id), "--reason", "device lost"],
        catch_exceptions=False,
    )
    assert revoked.exit_code == 0, revoked.output
    assert revoked.stdout.strip() == "1"
    first_page = runner.invoke(
        app, ["system-events", "list", "--limit", "1"], catch_exceptions=False
    )
    assert first_page.exit_code == 0, first_page.output
    page = json.loads(first_page.stdout)
    assert len(page["items"]) == 1
    second_page = runner.invoke(
        app,
        ["system-events", "list", "--cursor", page["next_cursor"]],
        catch_exceptions=False,
    )
    assert second_page.exit_code == 0, second_page.output
    second = json.loads(second_page.stdout)
    assert second["next_cursor"] is None
    assert {e["type"] for e in page["items"] + second["items"]} == {
        "AdminBootstrapped",
        "SessionRevoked",
    }
    with Session(app_database) as db, db.begin():
        designers = Group(name="Designers")
        db.add(designers)
        db.flush()
        db.add(GroupMembership(group_id=designers.id, user_id=uid, source=Source.local))
    archive = tmp_path / "draft.zip"
    archive.write_bytes(b"not an archive")
    for verb in ("validate", "deploy"):
        rejected = runner.invoke(
            app, ["definitions", verb, str(archive)], catch_exceptions=False
        )
        assert rejected.exit_code == 1 and not rejected.stdout
        assert json.loads(rejected.stderr)["type"] == problem_type("invalid_archive")
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("process.bpmn", DRAFT)
        bundle.writestr("assets/example", b"x" * 70000)
    valid = runner.invoke(
        app, ["definitions", "validate", str(archive)], catch_exceptions=False
    )
    assert (valid.exit_code, valid.output) == (0, "")
    deployed = runner.invoke(
        app, ["definitions", "deploy", str(archive)], catch_exceptions=False
    )
    assert deployed.exit_code == 0, deployed.output
    view = json.loads(deployed.stdout)
    assert view["unbound_webhooks"] == ["finance"]
    assert "cannot use the webhook finance" in deployed.stderr
    view["unbound_webhooks"] = None
    definition_id = view["id"]
    resource_ids.add(definition_id)
    assert view["version"] == 1 and view["start_ref"] == "author"
    shown = runner.invoke(
        app, ["definitions", "show", definition_id], catch_exceptions=False
    )
    assert json.loads(shown.stdout) == view
    listed = runner.invoke(app, ["definitions", "list"], catch_exceptions=False)
    assert json.loads(listed.stdout) == {"items": [view], "next_cursor": None}

    def command(*args: str) -> dict[str, object]:
        result = runner.invoke(app, list(args), catch_exceptions=False)
        assert result.exit_code == 0, result.output
        return json.loads(result.stdout)

    url = "https://example.org/hooks/finance"
    created = command("webhooks", "create", "finance", "--url", url)
    assert str(created["secret"]).startswith("whsec_")
    assert created["used_by"] == ["Draft"]
    renamed = command("webhooks", "change", "finance", "--description", "Ledger")
    assert (renamed["description"], renamed["secret"]) == ("Ledger", None)
    del renamed["secret"]
    assert command("webhooks", "show", "finance") == renamed
    assert command("webhooks", "list")["items"] == [renamed]
    (declared,) = command("webhooks", "declared")["items"]
    assert (declared["name"], declared["status"]) == ("finance", "bound")
    deleted = runner.invoke(
        app, ["webhooks", "delete", "finance"], catch_exceptions=False
    )
    assert deleted.exit_code == 0, deleted.output
    for args, locale in ((["de-CH"], "de-CH"), ([], None)):
        chosen = runner.invoke(app, ["auth", "set-locale", *args])
        assert (chosen.exit_code, chosen.output) == (0, "")
        assert command("auth", "whoami")["locale"] == locale
    assert runner.invoke(app, ["auth", "set-locale", "German"]).exit_code == 2
    for change, stored in (
        ('{"theme": "dark"}', {"theme": "dark"}),
        ("{}", {"theme": "dark"}),
    ):
        assert command("auth", "set-preferences", "werkbank", change) == stored
        assert command("auth", "show-preferences", "werkbank") == stored
    refused = runner.invoke(app, ["auth", "set-preferences", "werkbank", "[1]"])
    assert refused.exit_code == 2
    listed = command("directory", "list")
    assert "jane" in [person["subject"] for person in listed["people"]]
    assert "Administrators" in [group["name"] for group in listed["groups"]]
    started = command("runs", "start", definition_id)
    run_id = str(started["id"])
    resource_ids.add(run_id)
    assert [step["id"] for step in started["active_steps"]] == ["write"]
    assert command("runs", "list")["items"] == [started]
    assert command("runs", "show", run_id) == started
    assert command("runs", "replay", run_id) == {
        "run_id": run_id,
        "head_seq": started["head_seq"],
        "mismatches": [],
    }
    (task,) = command("tasks", "list")["items"]
    resource_ids.add(task["id"])
    assert command("tasks", "show", task["id"]) == task
    done = command("tasks", "submit", task["id"], "--head-seq", str(task["head_seq"]))
    assert done["status"] == "completed"
    assert command("runs", "deliverables", run_id) == {
        "steps": {},
        "names": {},
        "labels": {},
        "links": {},
        "head_seq": done["head_seq"],
    }
    assert command("runs", "replay", run_id)["mismatches"] == []
    assert command("tasks", "list")["items"] == []
    events = command("runs", "events", run_id)["items"]
    assert [event["type"] for event in events] == [
        "RunStarted",
        "StepActivated",
        "TaskCreated",
        "TaskSubmitted",
        "ActivationClosed",
        "StepCompleted",
        "RunCompleted",
    ]
    assert command("runs", "tasks", run_id) == {"items": [], "next_cursor": None}
    (written,) = command("runs", "activations", run_id)["items"]
    assert (written["step_id"], written["status"]) == ("write", "done")
    reopened = command(
        *("runs", "revert", run_id, "write", "--reason", "Typo"),
        *("--head-seq", str(done["head_seq"])),
    )
    assert reopened["status"] == "running"
    restored = command(
        "runs", "undo-revert", run_id, "--head-seq", str(reopened["head_seq"])
    )
    assert restored["status"] == "completed"
    assert command("activations", "list") == {"items": [], "next_cursor": None}
    # Nobody closes this step by hand, so the route refuses.
    resource_ids.add(written["id"])
    refused = runner.invoke(
        app,
        ["activations", "close", written["id"], "--head-seq", str(done["head_seq"])],
    )
    assert refused.exit_code == 1
    cancelled = command("runs", "start", definition_id)
    cancelled_id = str(cancelled["id"])
    resource_ids.add(cancelled_id)
    named = command("runs", "rename", cancelled_id, "Mistaken start")
    assert named["name"] == "Mistaken start"
    stopped = command("runs", "cancel", cancelled_id, "--reason", "Mistaken start")
    assert stopped["status"] == "cancelled"
    assert command("runs", "archive", cancelled_id)["status"] == "archived"
    hidden = runner.invoke(
        app, ["definitions", "archive", "Draft"], catch_exceptions=False
    )
    assert (hidden.exit_code, hidden.output) == (0, "")
    assert command("definitions", "list")["items"] == []
    assert runner.invoke(app, ["auth", "logout"], catch_exceptions=False).exit_code == 0
    assert not token_file.exists()
    with Session(app_database) as db:
        assert (
            db.exec(select(LoginSession).where(LoginSession.user_id == uid))
            .one()
            .revoked_at
            == NOW
        )
        assert (
            db.exec(select(LoginSession).where(LoginSession.user_id == target_id))
            .one()
            .revoked_at
            == NOW
        )

    async def wait(seconds: int) -> None:
        await issuer.wait(seconds)
        issuer.outcome = "authorization_pending" if not issuer.polls else "success"

    monkeypatch.setattr(client, "sleep", wait)
    with patch.object(jwt.PyJWKClient, "fetch_data", return_value=issuer.jwks):
        device = runner.invoke(app, ["auth", "login"], catch_exceptions=False)
    assert device.exit_code == 0, device.output
    assert len(issuer.polls) == 2
    assert "Open https://example.org/confirm?code=ABCD-EFGH." in device.stderr
    assert "upstream" not in device.output + token_file.read_text()
    assert S_IMODE(token_file.stat().st_mode) == 0o600
    assert calls | ADMIN_ROUTES == {
        (method, path)
        for path, methods in transport.app.openapi()["paths"].items()
        for method in methods
    } - {
        # Browser authorisation redirects are not CLI operations (ADR-0012).
        ("get", "/api/v1/auth/login"),
        ("get", "/api/v1/auth/callback"),
        # Browsers and Werkbank read the enabled methods before login. The CLI
        # chooses its method with `login`, so it has no command for this (ADR-0076).
        ("get", "/api/v1/auth/methods"),
        # Load balancers probe the listener directly, including before login.
        ("get", "/healthz"),
        ("get", "/readyz"),
        # Bundle downloads write a file for a browser. A CLI download command is planned.
        ("get", "/api/v1/definitions/{id}/bundle"),
        ("get", "/api/v1/definitions/{id}/xml"),
    }


@pytest.mark.story("US-OPS-01")
def test_device_login_without_complete_uri_prints_code(
    app_database: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    issuer = DeviceIssuer()
    issuer.complete = False
    transport = issuer.app_transport(app_database)

    async def wait(seconds: int) -> None:
        await issuer.wait(seconds)

    monkeypatch.setattr(client, "sleep", wait)
    monkeypatch.setattr(
        client,
        "AsyncClient",
        lambda **kwargs: httpx2.AsyncClient(transport=transport, **kwargs),
    )
    monkeypatch.setattr(client, "user_state_path", lambda _: tmp_path / "state")
    monkeypatch.setattr(client, "user_config_path", lambda _: tmp_path)
    (tmp_path / "config.toml").write_text('server = "https://example.org"')
    with patch.object(jwt.PyJWKClient, "fetch_data", return_value=issuer.jwks):
        result = CliRunner().invoke(app, ["auth", "login"], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    assert "Open https://example.org/confirm and enter ABCD-EFGH." in result.stderr


class _Terminal:
    """Stand-in for sys.stdin when standard input is a terminal."""

    def isatty(self) -> bool:
        return True


@pytest.mark.parametrize(
    ("answer", "launches"),
    [("", True), ("y", True), ("yes", True), ("n", False), ("no", False)],
)
@pytest.mark.story("US-AUTH-05")
def test_login_page_offer_opens_browser(
    monkeypatch: pytest.MonkeyPatch, answer: str, launches: bool
) -> None:
    monkeypatch.setattr(sys, "stdin", _Terminal())
    monkeypatch.setattr(client.shutil, "which", lambda _: "/usr/bin/xdg-open")
    monkeypatch.setattr("builtins.input", lambda _: answer)
    opened = []
    monkeypatch.setattr(client.subprocess, "run", lambda cmd, **_: opened.append(cmd))
    client._offer_login_page("https://example.org/device")
    expected = [["xdg-open", "https://example.org/device"]] if launches else []
    assert opened == expected


@pytest.mark.story("US-AUTH-05")
def test_login_page_offer_skipped_without_terminal_or_opener(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO())
    monkeypatch.setattr(client.shutil, "which", lambda _: "/usr/bin/xdg-open")
    with patch("builtins.input", side_effect=AssertionError("prompted a pipe")):
        client._offer_login_page("https://example.org/device")
    monkeypatch.setattr(sys, "stdin", _Terminal())
    monkeypatch.setattr(client.shutil, "which", lambda _: None)
    with patch("builtins.input", side_effect=AssertionError("prompted a pipe")):
        client._offer_login_page("https://example.org/device")


@pytest.mark.story("US-OPS-01")
def test_http_localhost_login(
    app_database: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Session(app_database) as db, db.begin():
        user = bootstrap(db, CREDS["username"], CREDS["password"], at=NOW)
    transport = _transport(app_database)
    monkeypatch.setattr(
        client,
        "AsyncClient",
        lambda **kwargs: httpx2.AsyncClient(transport=transport, **kwargs),
    )
    monkeypatch.setattr(client, "user_config_path", lambda _: tmp_path)
    monkeypatch.setattr(client, "user_state_path", lambda _: tmp_path / "state")
    monkeypatch.setenv("PROZESSWERK_SERVER", "http://localhost:8001")
    runner = CliRunner()
    login = ["auth", "login", "--local", CREDS["username"]]
    password_input = CREDS["password"] + "\n"
    result = runner.invoke(
        app,
        [*login, "--server", "https://localhost:8001"],
        input=password_input,
        catch_exceptions=False,
    )
    assert result.exit_code == 0, result.output
    assert runner.invoke(app, ["auth", "whoami"], catch_exceptions=False).exit_code == 1
    result = runner.invoke(app, login, input=password_input, catch_exceptions=False)
    assert result.exit_code == 0, result.output
    result = runner.invoke(app, ["auth", "whoami"], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["id"] == str(user)


@pytest.mark.story("US-OPS-01")
@pytest.mark.parametrize(
    "url",
    [
        "http://example.org",
        "http://localhost.example.org",
        "http://localhost.",
        "http://127.0.0.1:8001",
        "http://localhost:8001/api/v1",
        "http://localhost:8001/?",
        "http://localhost:8001/#",
        "http://test:secret@localhost:8001",
        "https://example.org/?token=data",
        "https://test:secret@example.org",
    ],
)
def test_invalid_origin_fails_closed(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client, "user_config_path", lambda _: tmp_path)
    monkeypatch.setattr(
        client, "user_state_path", lambda _: pytest.fail("Invalid origin accepted")
    )
    result = CliRunner().invoke(
        app, ["auth", "whoami", "--server", url], catch_exceptions=False
    )
    assert result.exit_code == 1
    assert "Invalid server URL" in result.output
    assert "secret" not in result.output


@pytest.mark.story("US-OPS-01")
def test_no_server_configured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client, "user_config_path", lambda _: tmp_path)
    monkeypatch.delenv("PROZESSWERK_SERVER", raising=False)
    result = CliRunner().invoke(app, ["auth", "whoami"], catch_exceptions=False)
    assert result.exit_code == 1
    assert "No server configured" in result.output
    assert "PROZESSWERK_SERVER" in result.output


@pytest.mark.story("US-OPS-01")
def test_broken_configuration_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "config.toml").write_text("not [ valid", encoding="utf-8")
    monkeypatch.setattr(client, "user_config_path", lambda _: tmp_path)
    monkeypatch.delenv("PROZESSWERK_SERVER", raising=False)
    result = CliRunner().invoke(app, ["auth", "whoami"], catch_exceptions=False)
    assert result.exit_code == 1
    assert "Could not read the CLI configuration" in result.output


@pytest.mark.story("US-OPS-01")
def test_oversized_username_is_rejected_before_any_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        client, "user_state_path", lambda _: pytest.fail("Request attempted")
    )
    result = CliRunner().invoke(
        app,
        [
            "auth",
            "login",
            "--local",
            "a" * 256,
            "--server",
            "https://example.org",
        ],
        input="x\n",
        catch_exceptions=False,
    )
    assert result.exit_code == 1
    assert "Invalid username or password" in result.output


def _store_stale_token(state: Path, origin: str) -> None:
    """Write an openable token file that holds no valid refresh token."""
    state.mkdir(parents=True, exist_ok=True)
    token = state / (sha256(origin.encode()).hexdigest() + ".token")
    token.write_text("a-token-the-server-never-issued", encoding="utf-8")
    token.chmod(0o600)


@pytest.mark.story("US-OPS-01")
def test_connection_refused_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(client, "user_config_path", lambda _: tmp_path)
    monkeypatch.setattr(client, "user_state_path", lambda _: tmp_path / "state")
    _store_stale_token(tmp_path / "state", f"http://localhost:{port}/")
    result = CliRunner().invoke(
        app,
        ["auth", "whoami", "--server", f"http://localhost:{port}"],
        catch_exceptions=False,
    )
    assert result.exit_code == 1
    assert f"Could not reach http://localhost:{port}/" in result.output


@pytest.mark.story("US-OPS-01")
def test_local_state_error_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocker = tmp_path / "state"
    blocker.write_text("not a directory", encoding="utf-8")
    monkeypatch.setattr(client, "user_config_path", lambda _: tmp_path)
    monkeypatch.setattr(client, "user_state_path", lambda _: blocker)
    result = CliRunner().invoke(
        app,
        ["auth", "whoami", "--server", "https://example.org"],
        catch_exceptions=False,
    )
    assert result.exit_code == 1
    assert "The command failed" in result.output


def _local_login_app(
    app_database: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Point the CLI at the in-process local-login app."""
    transport = _transport(app_database)
    monkeypatch.setattr(
        client,
        "AsyncClient",
        lambda **kw: httpx2.AsyncClient(transport=transport, **kw),
    )
    monkeypatch.setattr(client, "user_config_path", lambda _: tmp_path)
    monkeypatch.setattr(client, "user_state_path", lambda _: tmp_path / "state")


@pytest.mark.story("US-OPS-01")
def test_whoami_without_login_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No token file in the state directory, so no request is made at all.
    monkeypatch.setattr(client, "user_config_path", lambda _: tmp_path)
    monkeypatch.setattr(client, "user_state_path", lambda _: tmp_path / "state")
    result = CliRunner().invoke(
        app,
        ["auth", "whoami", "--server", "https://example.org"],
        catch_exceptions=False,
    )
    assert result.exit_code == 1
    assert "Not logged in" in result.output
    assert "pwk auth login" in result.output


@pytest.mark.story("US-OPS-01")
def test_stale_token_is_named(
    app_database: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _local_login_app(app_database, tmp_path, monkeypatch)
    _store_stale_token(tmp_path / "state", "https://example.org/")
    result = CliRunner().invoke(
        app,
        ["auth", "whoami", "--server", "https://example.org"],
        catch_exceptions=False,
    )
    assert result.exit_code == 1
    assert "Not logged in" in result.output
    assert "pwk auth login" in result.output


@pytest.mark.story("US-OPS-01")
def test_local_login_rejection_is_named(
    app_database: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Session(app_database) as db, db.begin():
        bootstrap(db, CREDS["username"], CREDS["password"], at=NOW)
    _local_login_app(app_database, tmp_path, monkeypatch)
    result = CliRunner().invoke(
        app,
        [
            "auth",
            "login",
            "--local",
            CREDS["username"],
            "--server",
            "https://example.org",
        ],
        input="wrong\n",
        catch_exceptions=False,
    )
    assert result.exit_code == 1
    assert "rejected the username or password" in result.output


@pytest.mark.story("US-OPS-01")
def test_rate_limited_login_is_named(
    app_database: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Session(app_database) as db, db.begin():
        bootstrap(db, CREDS["username"], CREDS["password"], at=NOW)
    _local_login_app(app_database, tmp_path, monkeypatch)
    runner = CliRunner()
    login = [
        "auth",
        "login",
        "--local",
        CREDS["username"],
        "--server",
        "https://example.org",
    ]
    for _ in range(3):
        result = runner.invoke(app, login, input="wrong\n", catch_exceptions=False)
        assert result.exit_code == 1, result.output
        assert "rejected the username or password" in result.output
    result = runner.invoke(app, login, input="wrong\n", catch_exceptions=False)
    assert result.exit_code == 1
    assert "rate-limited" in result.output


@pytest.mark.story("US-OPS-01")
def test_unexpected_status_is_named(
    app_database: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The in-process app has no federation, so the device endpoint 404s.
    _local_login_app(app_database, tmp_path, monkeypatch)
    result = CliRunner().invoke(
        app,
        ["auth", "login", "--server", "https://example.org"],
        catch_exceptions=False,
    )
    assert result.exit_code == 1
    assert "answered HTTP 404" in result.output
    assert "POST /api/v1/auth/cli/device" in result.output


@pytest.mark.story("US-OPS-01")
def test_configure_logging_levels() -> None:
    root = logging.getLogger()
    saved = root.handlers[:]
    try:
        root.handlers.clear()
        _configure_logging(verbose=False, quiet=False)
        assert root.level == logging.INFO
        assert [type(h) for h in root.handlers] == [logging.StreamHandler]
        for name in ("httpx2", "httpcore2"):
            assert logging.getLogger(name).level == logging.WARNING
        _configure_logging(verbose=True, quiet=False)
        assert root.level == logging.DEBUG
        for name in ("httpx2", "httpcore2"):
            assert logging.getLogger(name).level == logging.INFO
        _configure_logging(verbose=False, quiet=True)
        assert root.level == logging.WARNING
        assert logging.getLogger("httpx2").level == logging.WARNING
    finally:
        for handler in root.handlers:
            if handler not in saved:
                handler.close()
        root.handlers[:] = saved
        root.setLevel(logging.WARNING)
        for name in ("httpx2", "httpcore2"):
            logging.getLogger(name).setLevel(logging.NOTSET)


@pytest.mark.story("US-OPS-01")
def test_failure_cause_shown_unless_quiet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(client, "user_config_path", lambda _: tmp_path)
    monkeypatch.setattr(client, "user_state_path", lambda _: tmp_path / "state")
    _store_stale_token(tmp_path / "state", f"http://localhost:{port}/")
    runner = CliRunner()
    root = logging.getLogger()
    saved_level, saved_handlers = root.level, root.handlers[:]
    try:
        root.handlers.clear()
        default = runner.invoke(
            app,
            ["auth", "whoami", "--server", f"http://localhost:{port}"],
            catch_exceptions=False,
        )
        assert default.exit_code == 1
        assert "INFO prozesswerk.cli.client Connection failed" in default.output
        plain = runner.invoke(
            app,
            ["--quiet", "auth", "whoami", "--server", f"http://localhost:{port}"],
            catch_exceptions=False,
        )
        assert plain.exit_code == 1
        assert "Could not reach" in plain.output
        assert "prozesswerk.cli.client" not in plain.output
    finally:
        for handler in root.handlers:
            if handler not in saved_handlers:
                handler.close()
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)


@pytest.mark.story("US-OPS-01")
def test_verbose_logs_the_failure_cause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(client, "user_config_path", lambda _: tmp_path)
    monkeypatch.setattr(client, "user_state_path", lambda _: tmp_path / "state")
    _store_stale_token(tmp_path / "state", f"http://localhost:{port}/")
    with caplog.at_level(logging.DEBUG, logger="prozesswerk.cli.client"):
        result = CliRunner().invoke(
            app,
            ["--verbose", "auth", "whoami", "--server", f"http://localhost:{port}"],
            catch_exceptions=False,
        )
    assert result.exit_code == 1
    assert f"Could not reach http://localhost:{port}/" in result.output
    assert any(record.exc_info for record in caplog.records)
