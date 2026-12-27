"""HTTP client and per-server CLI credential storage."""

import asyncio
import fcntl
import logging
import os
import shutil
import subprocess
import sys
from asyncio import sleep
from collections.abc import Sequence
from dataclasses import dataclass, field
from gettext import gettext as _
from hashlib import sha256
from pathlib import Path
from stat import S_IMODE
from tempfile import TemporaryDirectory
from tomllib import TOMLDecodeError
from typing import Any, Literal
from urllib.parse import quote
from uuid import UUID

import typer
from httpx2 import AsyncClient, HTTPError, HTTPStatusError, RequestError, Response
from platformdirs import user_config_path, user_state_path
from pydantic import HttpUrl, ValidationError, field_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    SettingsError,
    TomlConfigSettingsSource,
)
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedError, WebSocketException

from ..api.admin_schemas import (
    CreateGroup,
    DeactivateRequest,
    DisplayNameChange,
    GroupPage,
    GroupView,
    MembershipResult,
    PasswordChange,
    UserPage,
    UserView,
)
from ..api.problems import BASE, Problem
from ..schemas import (
    ArchiveProcess,
    CancelRun,
    CloseVote,
    CurrentUser,
    DefinitionPage,
    DefinitionProblem,
    DefinitionView,
    Deliverables,
    DevicePoll,
    DeviceStart,
    Directory,
    EventPage,
    LocalCredentials,
    LocaleChange,
    OpenVotePage,
    Pending,
    Preferences,
    RefreshRequest,
    RenameRun,
    ReplayReport,
    RevertRun,
    RevokeRequest,
    RevokeResult,
    RunNotice,
    RunPage,
    RunProgress,
    RunStatus,
    RunTaskList,
    RunView,
    StartRun,
    Submission,
    SystemEvents,
    TaskPage,
    TaskView,
    TokenPair,
    UndoRevert,
    WebhookChange,
    WebhookDeclarationList,
    WebhookList,
    WebhookResult,
    WebhookView,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Revoke:
    """One administrative revocation command and its retry key."""

    user_id: UUID
    reason: str
    key: str


@dataclass(frozen=True)
class Deactivate:
    """One account deactivation and its retry key."""

    user_id: UUID
    reason: str
    key: str


@dataclass(frozen=True)
class SetDisplayName:
    """One local display name change and its retry key."""

    user_id: UUID
    display_name: str
    key: str


@dataclass(frozen=True)
class SetLocale:
    """The caller’s new language, or none."""

    body: LocaleChange


@dataclass(frozen=True)
class SetPreferences:
    """Changes to the settings one interface keeps for the caller."""

    interface: str
    changes: Preferences


@dataclass(frozen=True)
class Reactivate:
    """Allow a deactivated account to sign in again, with its retry key."""

    user_id: UUID
    key: str


@dataclass(frozen=True)
class ListEvents:
    """Page through the administrator audit log."""

    limit: int
    cursor: UUID | None


@dataclass(frozen=True)
class Deploy:
    """Upload a definition with a retry key and its media type."""

    bundle: bytes
    key: UUID
    media_type: str


@dataclass(frozen=True)
class Validate:
    """Check a definition without deploying it."""

    bundle: bytes
    media_type: str


@dataclass(frozen=True)
class ListDefinitions:
    """Page through deployed versions, optionally only startable ones."""

    limit: int
    cursor: UUID | None
    startable: bool = False
    archived: bool = False


@dataclass(frozen=True)
class ArchiveDefinition:
    """Archive a process in all its versions."""

    body: ArchiveProcess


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
        | RunTaskList
        | OpenVotePage
        | RunProgress
        | Deliverables
        | Directory
        | Preferences
        | UserPage
        | GroupPage
        | WebhookList
        | WebhookView
        | WebhookDeclarationList
    ]
    params: dict[str, str] | None = None


@dataclass(frozen=True)
class RunChange:
    """Start a run or submit work with a retry key."""

    endpoint: str
    body: (
        StartRun
        | Submission
        | CancelRun
        | RenameRun
        | RevertRun
        | UndoRevert
        | CloseVote
        | None
    )
    key: UUID


@dataclass(frozen=True)
class ListWork:
    """Page through visible runs or assigned tasks."""

    endpoint: Literal["runs", "tasks"]
    limit: int
    cursor: str | None
    run: UUID | None = None
    team: str | None = None
    archived: bool = False
    status: Sequence[RunStatus] = ()


@dataclass(frozen=True)
class SaveWebhook:
    """Create a webhook, or change the given settings of an existing one.

    `bearer` sets or clears the token. A header or query parameter mapped to None
    is removed.
    """

    name: str
    create: bool
    settings: dict[str, object]
    bearer: dict[str, str] | Literal["keep"] | None = field(repr=False)
    headers: dict[str, dict[str, object] | None] = field(repr=False)
    query: dict[str, dict[str, object] | None] = field(repr=False)


@dataclass(frozen=True)
class DeleteWebhook:
    """Delete a webhook, so later events for its name record `unbound`."""

    name: str


@dataclass(frozen=True)
class Watch:
    """Print change notices for the caller's runs until stopped."""


@dataclass(frozen=True)
class Create:
    """Create a local account or group with a retry key."""

    body: CreateGroup | LocalCredentials
    key: UUID


@dataclass(frozen=True)
class SetPassword:
    """One local password change and its retry key. Passwords stay out of reprs."""

    user_id: UUID
    password: str = field(repr=False)
    current_password: str | None = field(repr=False)
    key: str


@dataclass(frozen=True)
class Membership:
    """Change one local membership."""

    method: Literal["PUT", "DELETE"]
    endpoint: str


Action = (
    Get
    | Create
    | Membership
    | SetPassword
    | RunChange
    | ListWork
    | Literal["login", "whoami", "logout"]
    | Revoke
    | Deactivate
    | Reactivate
    | SetDisplayName
    | SetLocale
    | SetPreferences
    | ListEvents
    | SaveWebhook
    | DeleteWebhook
    | Deploy
    | Validate
    | ListDefinitions
    | ArchiveDefinition
    | ShowDefinition
    | Watch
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
    url = grant.verification_uri_complete or grant.verification_uri
    if grant.verification_uri_complete is None:
        typer.echo(
            _("Open {url} and enter {code}.").format(
                url=grant.verification_uri, code=grant.user_code
            ),
            err=True,
        )
    else:
        typer.echo(
            _("Open {url}.").format(url=grant.verification_uri_complete), err=True
        )
    _offer_login_page(url)
    body = DevicePoll(ticket=grant.ticket)
    delay = grant.interval
    async with asyncio.timeout(grant.expires_in):
        while True:
            await sleep(delay)
            response = await http.post("auth/cli/token", json=body.model_dump())
            if response.status_code != 202:
                return response
            delay = Pending.model_validate_json(response.content).interval


def _offer_login_page(url: str) -> None:
    """Offer to open the login page when a terminal and xdg-open exist."""
    if not sys.stdin.isatty() or shutil.which("xdg-open") is None:
        return
    answer = input(_("Open the login page in your browser? [Y/n] "))
    if answer.strip().lower() in {"", "y", "yes"}:
        subprocess.run(["xdg-open", url], check=False)
        typer.echo(_("Opened the login page in your browser."), err=True)


async def _request(
    server: str,
    path: Path,
    action: Action,
    credentials: LocalCredentials | None,
) -> str:
    """Refresh the session, perform the action and return the access token."""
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
        elif isinstance(action, (Deploy, Validate)):
            headers["Content-Type"] = action.media_type
            endpoint = "definitions/validate"
            if isinstance(action, Deploy):
                headers["Idempotency-Key"] = str(action.key)
                endpoint = "definitions"
            response = await http.post(endpoint, content=action.bundle, headers=headers)
            if response.status_code == 422:
                error = DefinitionProblem.model_validate_json(response.content)
                typer.echo(error.model_dump_json(exclude_unset=True), err=True)
                raise typer.Exit(1)
            response.raise_for_status()
            if isinstance(action, Deploy):
                deployed = DefinitionView.model_validate_json(response.content)
                typer.echo(deployed.model_dump_json())
                for webhook in deployed.unbound_webhooks or []:
                    typer.echo(
                        _(
                            "Warning: this definition cannot use the webhook "
                            "{name}. Its events are not sent."
                        ).format(name=webhook),
                        err=True,
                    )
        elif isinstance(action, ArchiveDefinition):
            response = await http.post(
                "definitions/archive", json=action.body.model_dump(), headers=headers
            )
            response.raise_for_status()
        elif isinstance(action, ShowDefinition):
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
        elif isinstance(action, SetPassword):
            headers["Idempotency-Key"] = action.key
            change = PasswordChange(
                password=action.password, current_password=action.current_password
            )
            response = await http.post(
                f"users/{action.user_id}/password",
                json=change.model_dump(exclude_none=True),
                headers=headers,
            )
            response.raise_for_status()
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
                json=None
                if action.body is None
                else action.body.model_dump(mode="json"),
                headers=headers,
            )
            response.raise_for_status()
            typer.echo(RunView.model_validate_json(response.content).model_dump_json())
        elif isinstance(action, (ListEvents, ListDefinitions, ListWork)):
            params: dict[str, str | list[str]] = {"limit": str(action.limit)}
            if action.cursor is not None:
                params["cursor"] = str(action.cursor)
            if isinstance(action, ListDefinitions) and action.startable:
                params["startable"] = "true"
            if isinstance(action, ListDefinitions) and action.archived:
                params["archived"] = "true"
            page: type[SystemEvents | DefinitionPage | RunPage | TaskPage]
            if isinstance(action, ListWork):
                endpoint = action.endpoint
                if action.run is not None:
                    params["run"] = str(action.run)
                if action.team is not None:
                    params["team"] = action.team
                if action.archived:
                    params["archived"] = "true"
                if action.status:
                    params["status"] = list(action.status)
                page = RunPage if endpoint == "runs" else TaskPage
            elif isinstance(action, ListEvents):
                endpoint, page = "system-events", SystemEvents
            else:
                endpoint, page = "definitions", DefinitionPage
            response = await http.get(endpoint, headers=headers, params=params)
            response.raise_for_status()
            typer.echo(page.model_validate_json(response.content).model_dump_json())
        elif isinstance(action, SaveWebhook):
            endpoint = f"webhooks/{quote(action.name, safe='')}"
            stored: dict[str, Any] = {}
            if not action.create:
                response = await http.get(endpoint, headers=headers)
                response.raise_for_status()
                stored = WebhookView.model_validate_json(response.content).model_dump(
                    include=set(WebhookChange.model_fields)
                )
            response = await http.put(
                endpoint,
                json=_webhook_body(stored, action),
                params={"create": "true"} if action.create else None,
                headers=headers,
            )
            response.raise_for_status()
            typer.echo(
                WebhookResult.model_validate_json(response.content).model_dump_json()
            )
        elif isinstance(action, DeleteWebhook):
            response = await http.delete(
                f"webhooks/{quote(action.name, safe='')}", headers=headers
            )
            response.raise_for_status()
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
        elif isinstance(action, SetDisplayName):
            headers["Idempotency-Key"] = action.key
            renamed = DisplayNameChange(display_name=action.display_name)
            response = await http.post(
                f"users/{action.user_id}/display-name",
                json=renamed.model_dump(),
                headers=headers,
            )
            response.raise_for_status()
        elif isinstance(action, SetLocale):
            response = await http.put(
                "auth/me/locale", json=action.body.model_dump(), headers=headers
            )
            response.raise_for_status()
        elif isinstance(action, SetPreferences):
            response = await http.patch(
                f"auth/me/preferences/{quote(action.interface, safe='')}",
                json=action.changes.model_dump(),
                headers=headers,
            )
            response.raise_for_status()
            typer.echo(
                Preferences.model_validate_json(response.content).model_dump_json()
            )
        elif isinstance(action, Reactivate):
            headers["Idempotency-Key"] = action.key
            response = await http.post(
                f"users/{action.user_id}/reactivate", headers=headers
            )
            response.raise_for_status()
        elif isinstance(action, Deactivate):
            headers["Idempotency-Key"] = action.key
            response = await http.post(
                f"users/{action.user_id}/deactivate",
                json=DeactivateRequest(reason=action.reason).model_dump(),
                headers=headers,
            )
            response.raise_for_status()
            typer.echo(
                MembershipResult.model_validate_json(response.content).model_dump_json()
            )
        return tokens.access_token


def _webhook_body(stored: dict[str, Any], action: SaveWebhook) -> dict[str, Any]:
    """Apply the changes to the stored settings. The server checks the result."""
    body = {**stored, **action.settings}
    if action.bearer != "keep":
        body["bearer"] = action.bearer
    for key, changes in (("headers", action.headers), ("query", action.query)):
        items = {item["name"]: item for item in body.get(key, [])}
        for name, item in changes.items():
            items.pop(name, None)
            if item is not None:
                items[name] = {"name": name, **item}
        body[key] = list(items.values())
    return body


async def _watch(origin: str, token: str) -> None:
    """Print notices until the server asks for a new token or a reconnect."""
    url = "ws" + origin.removeprefix("http") + "api/v1/updates"
    headers = {"Authorization": f"Bearer {token}"}
    async with connect(url, additional_headers=headers, proxy=None) as ws:
        try:
            async for message in ws:
                notice = RunNotice.model_validate_json(message)
                typer.echo(notice.model_dump_json())
        except ConnectionClosedError as exc:
            # 4401: the access token expired. 1012: the server lost track.
            if exc.rcvd is None or exc.rcvd.code not in (1012, 4401):
                raise


def _server_error(exc: ValidationError) -> str:
    """Name the configuration problem without echoing the rejected values."""
    errors = exc.errors(include_url=False, include_input=False)
    locations = {error["loc"][0] for error in errors}
    if "server" in locations:
        if any(error["type"] == "missing" for error in errors):
            return _(
                "No server configured. Pass --server, set PROZESSWERK_SERVER, "
                "or set server in the prozesswerk config.toml."
            )
        return _(
            "Invalid server URL. Use HTTPS, or HTTP with host localhost, "
            "without credentials, a path, a query string or a fragment."
        )
    return _("Invalid username or password.")


def _status_error(exc: HTTPStatusError, origin: str, username: str | None) -> str:
    """Turn an HTTP error status into one actionable sentence."""
    status = exc.response.status_code
    if status == 401:
        if username is not None:
            return _("Login failed. The server rejected the username or password.")
        return _("Not logged in, or the session ended. Run pwk auth login again.")
    if status == 429:
        return _("The server rate-limited this request. Wait, then try again.")
    request = exc.response.request
    message = _(
        "The server at {origin} answered HTTP {status} for {method} {path}."
    ).format(origin=origin, status=status, method=request.method, path=request.url.path)
    try:
        problem = Problem.model_validate_json(exc.response.content)
    except ValidationError:
        return message
    if not problem.type.startswith(BASE):
        return message
    details = problem.model_dump(exclude={"type", "title", "status"})
    reason = " ".join([problem.type.removeprefix(BASE), *map(str, details.values())])
    return _("{message} Reason: {reason}.").format(message=message, reason=reason)


def run(
    action: Action,
    server: str | None,
    *,
    username: str | None = None,
) -> None:
    """Serialise credential rotation across CLI processes on this host."""
    try:
        settings = (
            ClientSettings(server=server) if server is not None else ClientSettings()
        )
        origin = str(settings.server)
        credentials = None
        if username is not None:
            credentials = LocalCredentials(
                username=username,
                password=typer.prompt(_("Password"), hide_input=True, err=True),
            )
    except (SettingsError, TOMLDecodeError, OSError):
        # pydantic-settings does not wrap TOML syntax or read errors.
        typer.echo(
            _("Could not read the CLI configuration. Check config.toml."), err=True
        )
        raise typer.Exit(1) from None
    except ValidationError as exc:
        typer.echo(_server_error(exc), err=True)
        raise typer.Exit(1) from None
    try:
        state = user_state_path("prozesswerk")
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = state / (sha256(origin.encode()).hexdigest() + ".token")
        while True:
            # Lock the directory, not the file that an atomic replacement supersedes.
            directory = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                fcntl.flock(directory, fcntl.LOCK_EX)
                token = asyncio.run(_request(origin, path, action, credentials))
            finally:
                os.close(directory)
            if not isinstance(action, Watch):
                return
            # Watch without the lock, so other commands can rotate the token.
            asyncio.run(_watch(origin, token))
    except HTTPStatusError as exc:
        logger.info("Server error response", exc_info=True)
        typer.echo(_status_error(exc, origin, username), err=True)
        raise typer.Exit(1) from None
    except RequestError as exc:
        logger.info("Connection failed", exc_info=True)
        typer.echo(
            _("Could not reach {origin}: {reason}.").format(origin=origin, reason=exc),
            err=True,
        )
        raise typer.Exit(1) from None
    except FileNotFoundError:
        # No stored token: the user never logged in to this server here.
        typer.echo(
            _("Not logged in, or the session ended. Run pwk auth login again."),
            err=True,
        )
        raise typer.Exit(1) from None
    except (HTTPError, OSError, ValueError, WebSocketException) as exc:
        logger.info("Command failed", exc_info=True)
        typer.echo(_("The command failed: {reason}.").format(reason=exc), err=True)
        raise typer.Exit(1) from None
