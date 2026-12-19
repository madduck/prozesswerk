"""HTTP client and per-server CLI credential storage."""

import asyncio
import fcntl
import os
from asyncio import sleep
from dataclasses import dataclass
from gettext import gettext as _
from hashlib import sha256
from pathlib import Path
from stat import S_IMODE
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID

import typer
from httpx2 import AsyncClient, HTTPError, Response
from platformdirs import user_config_path, user_state_path
from pydantic import HttpUrl, field_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

from ..api.admin_schemas import (
    CreateGroup,
    GroupPage,
    GroupView,
    MembershipResult,
    UserPage,
    UserView,
)
from ..api.schemas import (
    CurrentUser,
    DefinitionPage,
    DefinitionProblem,
    DefinitionView,
    Deliverables,
    DevicePoll,
    DeviceStart,
    EventPage,
    LocalCredentials,
    Pending,
    RefreshRequest,
    ReplayReport,
    RevokeRequest,
    RevokeResult,
    RunPage,
    RunView,
    StartRun,
    Submission,
    SystemEvents,
    TaskPage,
    TaskView,
    TokenPair,
)


@dataclass(frozen=True)
class Revoke:
    """One administrative revocation command and its retry key."""

    user_id: UUID
    reason: str
    key: str


@dataclass(frozen=True)
class ListEvents:
    """Page through the administrator audit log."""

    limit: int
    cursor: UUID | None


@dataclass(frozen=True)
class Deploy:
    """Upload a definition with a retry key."""

    bundle: bytes
    key: UUID


@dataclass(frozen=True)
class ListDefinitions:
    """Page through deployed versions."""

    limit: int
    cursor: UUID | None


@dataclass(frozen=True)
class ShowDefinition:
    """Fetch one deployed version."""

    definition_id: UUID


@dataclass(frozen=True)
class Get:
    """Fetch a resource or page and validate its response."""

    endpoint: str
    model: type[
        RunView
        | EventPage
        | TaskView
        | ReplayReport
        | Deliverables
        | UserPage
        | GroupPage
    ]
    params: dict[str, str] | None = None


@dataclass(frozen=True)
class RunChange:
    """Start a run or submit work with a retry key."""

    endpoint: str
    body: StartRun | Submission
    key: UUID


@dataclass(frozen=True)
class ListWork:
    """Page through visible runs or assigned tasks."""

    endpoint: Literal["runs", "tasks"]
    limit: int
    cursor: UUID | None


@dataclass(frozen=True)
class Create:
    """Create a local account or group with a retry key."""

    body: CreateGroup | LocalCredentials
    key: UUID


@dataclass(frozen=True)
class Membership:
    """Change one local membership."""

    method: Literal["PUT", "DELETE"]
    endpoint: str


Action = (
    Get
    | Create
    | Membership
    | RunChange
    | ListWork
    | Literal["login", "whoami", "logout"]
    | Revoke
    | ListEvents
    | Deploy
    | ListDefinitions
    | ShowDefinition
)


class ClientSettings(BaseSettings):
    """Resolve a trusted server origin from flags, environment, then TOML."""

    model_config = SettingsConfigDict(
        env_prefix="PROZESSWERK_", hide_input_in_errors=True
    )
    server: HttpUrl

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Keep secrets out of the config file and ignore dotenv files."""
        return (
            init_settings,
            env_settings,
            TomlConfigSettingsSource(
                settings_cls, user_config_path("prozesswerk") / "config.toml"
            ),
        )

    @field_validator("server")
    @classmethod
    def check_origin(cls, url: HttpUrl) -> HttpUrl:
        """Require an origin without credentials, using HTTPS except on localhost."""
        if (
            (url.scheme == "http" and url.host != "localhost")
            or url.username
            or url.password
            or url.query is not None
            or url.fragment is not None
            or url.path != "/"
        ):
            raise ValueError("invalid_server_origin")
        return url


def _save(path: Path, token: str) -> None:
    with TemporaryDirectory(dir=path.parent) as tmp:
        pending = Path(tmp) / "token"
        pending.touch(mode=0o600)
        pending.write_text(token, encoding="utf-8")
        pending.replace(path)


async def _device(http: AsyncClient) -> Response:
    response = await http.post("auth/cli/device")
    response.raise_for_status()
    grant = DeviceStart.model_validate_json(response.content)
    typer.echo(
        _("Open {url} and enter {code}.").format(
            url=grant.verification_uri, code=grant.user_code
        ),
        err=True,
    )
    body = DevicePoll(ticket=grant.ticket)
    delay = grant.interval
    async with asyncio.timeout(grant.expires_in):
        while True:
            await sleep(delay)
            response = await http.post("auth/cli/token", json=body.model_dump())
            if response.status_code != 202:
                return response
            delay = Pending.model_validate_json(response.content).interval


async def _request(
    server: str,
    path: Path,
    action: Action,
    credentials: LocalCredentials | None,
) -> None:
    async with AsyncClient(
        base_url=server + "api/v1/",
        headers={"X-Prozesswerk-Request": "1"},
        trust_env=False,
    ) as http:
        if action == "login" and credentials is None:
            response = await _device(http)
        elif credentials is not None:
            response = await http.post(
                "auth/local/login", json=credentials.model_dump()
            )
        else:
            with os.fdopen(
                os.open(path, os.O_RDONLY | os.O_NOFOLLOW), encoding="utf-8"
            ) as stream:
                info = os.fstat(stream.fileno())
                if S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid():
                    raise PermissionError
                body = RefreshRequest(refresh_token=stream.read())
            response = await http.post("auth/refresh", json=body.model_dump())
        response.raise_for_status()
        tokens = TokenPair.model_validate_json(response.content)
        _save(path, tokens.refresh_token)
        headers = {"Authorization": f"Bearer {tokens.access_token}"}
        if action == "whoami":
            response = await http.get("auth/me", headers=headers)
            response.raise_for_status()
            typer.echo(
                CurrentUser.model_validate_json(response.content).model_dump_json()
            )
        elif action == "logout":
            response = await http.post("auth/logout", headers=headers)
            response.raise_for_status()
            path.unlink()
        elif isinstance(action, (Deploy, ShowDefinition)):
            if isinstance(action, Deploy):
                headers["Content-Type"] = "application/zip"
                headers["Idempotency-Key"] = str(action.key)
                response = await http.post(
                    "definitions", content=action.bundle, headers=headers
                )
                if response.status_code == 422:
                    error = DefinitionProblem.model_validate_json(response.content)
                    typer.echo(error.model_dump_json(exclude_unset=True), err=True)
                    raise typer.Exit(1)
            else:
                response = await http.get(
                    f"definitions/{action.definition_id}", headers=headers
                )
            response.raise_for_status()
            typer.echo(
                DefinitionView.model_validate_json(response.content).model_dump_json()
            )
        elif isinstance(action, Get):
            response = await http.get(
                action.endpoint, headers=headers, params=action.params
            )
            response.raise_for_status()
            typer.echo(
                action.model.model_validate_json(response.content).model_dump_json()
            )
        elif isinstance(action, Create):
            headers["Idempotency-Key"] = str(action.key)
            endpoint_name, view = (
                ("groups", GroupView)
                if isinstance(action.body, CreateGroup)
                else ("users", UserView)
            )
            response = await http.post(
                endpoint_name, json=action.body.model_dump(), headers=headers
            )
            response.raise_for_status()
            typer.echo(view.model_validate_json(response.content).model_dump_json())
        elif isinstance(action, Membership):
            response = await http.request(
                action.method, action.endpoint, headers=headers
            )
            response.raise_for_status()
            typer.echo(
                MembershipResult.model_validate_json(response.content).model_dump_json()
            )
        elif isinstance(action, RunChange):
            headers["Idempotency-Key"] = str(action.key)
            response = await http.post(
                action.endpoint,
                json=action.body.model_dump(mode="json"),
                headers=headers,
            )
            response.raise_for_status()
            typer.echo(RunView.model_validate_json(response.content).model_dump_json())
        elif isinstance(action, (ListEvents, ListDefinitions, ListWork)):
            params = {"limit": str(action.limit)}
            if action.cursor is not None:
                params["cursor"] = str(action.cursor)
            endpoint: str
            page: type[SystemEvents | DefinitionPage | RunPage | TaskPage]
            if isinstance(action, ListWork):
                endpoint = action.endpoint
                page = RunPage if endpoint == "runs" else TaskPage
            elif isinstance(action, ListEvents):
                endpoint, page = "system-events", SystemEvents
            else:
                endpoint, page = "definitions", DefinitionPage
            response = await http.get(endpoint, headers=headers, params=params)
            response.raise_for_status()
            typer.echo(page.model_validate_json(response.content).model_dump_json())
        elif isinstance(action, Revoke):
            headers["Idempotency-Key"] = action.key
            request = RevokeRequest(reason=action.reason)
            response = await http.post(
                f"users/{action.user_id}/sessions/revoke",
                json=request.model_dump(),
                headers=headers,
            )
            response.raise_for_status()
            typer.echo(RevokeResult.model_validate_json(response.content).revoked)


def run(
    action: Action,
    server: str | None,
    *,
    username: str | None = None,
) -> None:
    """Serialise credential rotation across CLI processes on this host."""
    try:
        settings = (
            ClientSettings(server=HttpUrl(server))
            if server is not None
            else ClientSettings()
        )
        origin = str(settings.server)
        credentials = None
        if username is not None:
            credentials = LocalCredentials(
                username=username,
                password=typer.prompt(_("Password"), hide_input=True, err=True),
            )
        state = user_state_path("prozesswerk")
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = state / (sha256(origin.encode()).hexdigest() + ".token")
        # Lock the directory, not the file that an atomic replacement supersedes.
        directory = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            asyncio.run(_request(origin, path, action, credentials))
        finally:
            os.close(directory)
    except (ValueError, OSError, HTTPError):
        typer.echo(_("Request failed. Check the server settings and login."), err=True)
        raise typer.Exit(1) from None
