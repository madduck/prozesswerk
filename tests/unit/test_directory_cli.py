"""Exercise the directory command over HTTP without a database."""

import json
from hashlib import sha256
from pathlib import Path

import httpx2
import pytest
from typer.testing import CliRunner

from prozesswerk.cli import app, client

SERVER = "https://example.org/"
DIRECTORY = {
    "people": [
        {
            "provider": "local",
            "subject": "emily",
            "display_name": "Emily",
            "is_active": True,
        }
    ],
    "groups": [
        {
            "name": "Finance",
            "members": [
                {
                    "provider": "local",
                    "subject": "emily",
                    "display_name": "Emily",
                    "is_active": True,
                }
            ],
        }
    ],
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
        return httpx2.Response(200, json=DIRECTORY)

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


@pytest.mark.parametrize(
    ("args", "include"),
    [([], "false"), (["--include-inactive"], "true")],
)
def test_list(requests: list[httpx2.Request], args: list[str], include: str) -> None:
    result = CliRunner().invoke(
        app, ["directory", "list", *args], catch_exceptions=False
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == DIRECTORY
    (request,) = requests
    assert request.method == "GET"
    assert request.url.path == "/api/v1/directory"
    assert dict(request.url.params) == {"include_inactive": include}
