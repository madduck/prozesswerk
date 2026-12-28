"""Command-line entry point for prozesswerk."""

import importlib.metadata
import json
import logging
import subprocess
from datetime import UTC, datetime
from gettext import gettext as _
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID, uuid4

import typer
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session
from typer import _completion_shared  # Typer has no public completion API.

from ..auth.bootstrap import AdministratorExists, UsernameTaken, bootstrap
from ..config.auth import AuthSettings
from ..config.bundle import BundleConfig
from ..db.engine import database_engine
from ..schemas import (
    ArchiveProcess,
    CancelRun,
    CloseVote,
    Deliverables,
    Directory,
    EventPage,
    LocalCredentials,
    LocaleChange,
    OpenVotePage,
    Preferences,
    RenameRun,
    ReplayReport,
    RevertRun,
    RunProgress,
    RunStatus,
    RunTaskList,
    RunView,
    StartRun,
    Submission,
    TaskView,
    UndoRevert,
    Vote,
    WebhookDeclarationList,
    WebhookList,
    WebhookView,
)
from . import administration, client

app = typer.Typer(no_args_is_help=True, add_completion=False)
admin = typer.Typer(
    no_args_is_help=True, help=_("Set up the server as an administrator.")
)
app.add_typer(admin, name="admin")
app.add_typer(administration.users, name="users")
app.add_typer(administration.groups, name="groups")
auth = typer.Typer(
    no_args_is_help=True, help=_("Sign in, check who you are and sign out.")
)
app.add_typer(auth, name="auth")
definitions = typer.Typer(
    no_args_is_help=True, help=_("Deploy and inspect process definitions.")
)
app.add_typer(definitions, name="definitions")
directory = typer.Typer(
    no_args_is_help=True,
    help=_("List the people and groups that a process can name."),
)
app.add_typer(directory, name="directory")
runs = typer.Typer(no_args_is_help=True, help=_("Start, follow and inspect runs."))
app.add_typer(runs, name="runs")
activations = typer.Typer(
    no_args_is_help=True, help=_("List and close the votes that wait for you.")
)
app.add_typer(activations, name="activations")
tasks = typer.Typer(no_args_is_help=True, help=_("List, show and submit your tasks."))
app.add_typer(tasks, name="tasks")
sessions = typer.Typer(no_args_is_help=True, help=_("Manage user sessions."))
app.add_typer(sessions, name="sessions")
webhooks = typer.Typer(
    no_args_is_help=True, help=_("Manage the webhooks that definitions use.")
)
system_events = typer.Typer(
    no_args_is_help=True, help=_("Read the administrator audit log.")
)
app.add_typer(system_events, name="system-events")
app.add_typer(webhooks, name="webhooks")
completion = typer.Typer(
    no_args_is_help=True, help=_("Install or print the shell completion script.")
)
app.add_typer(completion, name="completion")

PROG_NAME = "pwk"
COMPLETE_VAR = "_PWK_COMPLETE"


def _configure_logging(verbose: bool, quiet: bool) -> None:
    """Log each failure cause at INFO and each request at DEBUG.

    httpx2 and httpcore2 log request headers at DEBUG, and the Authorization
    header carries the engine token, so those loggers never go below INFO.
    """
    root = logging.getLogger()
    if quiet:
        root.setLevel(logging.WARNING)
    else:
        root.setLevel(logging.DEBUG if verbose else logging.INFO)
        if not root.handlers:
            handler = logging.StreamHandler()
            handler.setFormatter(
                logging.Formatter("%(levelname)s %(name)s %(message)s")
            )
            root.addHandler(handler)
    for name in ("httpx2", "httpcore2"):
        logging.getLogger(name).setLevel(
            logging.INFO if verbose and not quiet else logging.WARNING
        )


@completion.command("install", help=_("Install shell completion for pwk."))
def install_completion(
    shell: Annotated[
        str | None,
        typer.Argument(help=_("bash, zsh, fish or powershell. Detected if omitted.")),
    ] = None,
) -> None:
    """Write the completion script and source it from the shell config."""
    name, path = _completion_shared.install(
        shell=shell, prog_name=PROG_NAME, complete_var=COMPLETE_VAR
    )
    typer.echo(
        _("Installed {shell} completion in {path}.").format(shell=name, path=path)
    )


@completion.command("show", help=_("Print the shell completion script for pwk."))
def show_completion(
    shell: Annotated[str, typer.Argument(help=_("bash, zsh, fish or powershell."))],
) -> None:
    """Print the script without writing any file."""
    typer.echo(
        _completion_shared.get_completion_script(
            prog_name=PROG_NAME, complete_var=COMPLETE_VAR, shell=shell
        )
    )


_CHECKOUT = Path(__file__).resolve().parents[3]


def describe_version(root: Path = _CHECKOUT) -> str:
    """Name the version from the git tags of root, or the installed one.

    An installed package has no checkout (the container image excludes .git),
    so it reports the version in its metadata.
    """
    if not (root / ".git").exists():
        return importlib.metadata.version("prozesswerk")
    described = subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "describe",
            "--tags",
            "--dirty",
            "--always",
            "--match",
            "v*",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return described.removeprefix("v")


def _show_version(value: bool) -> None:
    """Print the version and exit before any command runs."""
    if value:
        typer.echo(f"{PROG_NAME} {describe_version()}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_show_version,
            is_eager=True,
            help=_("Show the version computed from git and exit."),
        ),
    ] = False,
    verbose: Annotated[
        bool,
        typer.Option(
            "--verbose",
            "-v",
            help=_("Log each request the CLI sends and receives."),
        ),
    ] = False,
    quiet: Annotated[
        bool,
        typer.Option(
            "--quiet",
            "-q",
            help=_("Show only the error message, without the failure cause."),
        ),
    ] = False,
) -> None:
    """Call the engine API from the command line."""
    _configure_logging(verbose, quiet)


Server = Annotated[
    str | None,
    typer.Option("--server", help=_("Server URL (HTTPS, or HTTP for localhost)")),
]


@auth.command(help=_("Sign in with a device code or a local account."))
def login(
    local: Annotated[
        str | None, typer.Option("--local", help=_("Local username"))
    ] = None,
    server: Server = None,
) -> None:
    """Store only the rotating engine refresh token."""
    client.run("login", server, username=local)


@auth.command(help=_("Show the current user and groups."))
def whoami(server: Server = None) -> None:
    """Fetch current grants from the server."""
    client.run("whoami", server)


@auth.command(help=_("End this session and remove its local token."))
def logout(server: Server = None) -> None:
    """Revoke the current session over HTTP."""
    client.run("logout", server)


@auth.command("set-locale", help=_("Choose your language, or clear the choice."))
def set_locale(
    locale: Annotated[
        str | None,
        typer.Argument(help=_("A language tag such as de or de-CH. Omit to clear.")),
    ] = None,
    server: Server = None,
) -> None:
    """Store the language of the signed-in account (ADR-0118)."""
    try:
        body = LocaleChange(locale=locale)
    except ValueError:
        raise typer.BadParameter(
            _("Enter a language tag such as de or de-CH."), param_hint="LOCALE"
        ) from None
    client.run(client.SetLocale(body), server)


Interface = Annotated[
    str, typer.Argument(help=_("The interface that owns the settings, e.g. werkbank."))
]


@auth.command("show-preferences", help=_("Show what an interface stored for you."))
def show_preferences(interface: Interface, server: Server = None) -> None:
    """Show the caller’s settings for one interface (ADR-0119)."""
    endpoint = f"auth/me/preferences/{quote(interface, safe='')}"
    client.run(client.Get(endpoint, Preferences), server)


@auth.command("set-preferences", help=_("Change what an interface stored for you."))
def set_preferences(
    interface: Interface,
    changes: Annotated[
        str, typer.Argument(help=_("A JSON object. A null value removes its key."))
    ],
    server: Server = None,
) -> None:
    """Merge changes into the caller’s settings and show the result."""
    try:
        body = Preferences.model_validate(json.loads(changes))
    except ValueError:
        raise typer.BadParameter(
            _("Enter a JSON object."), param_hint="CHANGES"
        ) from None
    client.run(client.SetPreferences(interface, body), server)


@definitions.command(help=_("Deploy a definition: a ZIP bundle or a .bpmn file."))
def deploy(
    bundle: Path,
    idempotency_key: UUID | None = None,
    server: Server = None,
) -> None:
    """Upload a ZIP bundle, or a .bpmn file as a bundle of that one file."""
    data, media_type = _read_definition(bundle)
    client.run(client.Deploy(data, idempotency_key or uuid4(), media_type), server)


@definitions.command(help=_("Check a definition without deploying it."))
def validate(bundle: Path, server: Server = None) -> None:
    """Print nothing if the definition can be deployed, or the first error."""
    client.run(client.Validate(*_read_definition(bundle)), server)


def _read_definition(bundle: Path) -> tuple[bytes, str]:
    limit = BundleConfig().max_bundle_bytes
    try:
        with bundle.open("rb") as stream:
            data = stream.read(limit + 1)
    except OSError:
        raise typer.BadParameter(_("Cannot read the bundle.")) from None
    if len(data) > limit:
        raise typer.BadParameter(_("The bundle exceeds 5 MiB."))
    if bundle.suffix.lower() == ".bpmn":
        return data, "application/bpmn+xml"
    return data, "application/zip"


@definitions.command("list", help=_("List deployed definitions, newest first."))
def list_definitions(
    limit: Annotated[int, typer.Option(min=1, max=200)] = 50,
    cursor: UUID | None = None,
    startable: Annotated[
        bool,
        typer.Option(help=_("Only the latest versions this account may start.")),
    ] = False,
    archived: Annotated[
        bool, typer.Option(help=_("Show archived processes instead of the others."))
    ] = False,
    server: Server = None,
) -> None:
    """Show one page of deployed versions."""
    client.run(client.ListDefinitions(limit, cursor, startable, archived), server)


@definitions.command(
    "archive", help=_("Archive a process, hiding every version of it from the list.")
)
def archive_process(
    name: Annotated[
        str, typer.Argument(help=_("The name of the process, as the list shows it."))
    ],
    server: Server = None,
) -> None:
    """Archive a process (administrators only). Deploying it again restores it."""
    try:
        body = ArchiveProcess(name=name)
    except ValueError:
        raise typer.BadParameter(
            _("This is not a process name."), param_hint="NAME"
        ) from None
    client.run(client.ArchiveDefinition(body), server)


@directory.command("list", help=_("List active logins and group names."))
def list_directory(
    include_inactive: Annotated[
        bool, typer.Option(help=_("Include deactivated accounts."))
    ] = False,
    server: Server = None,
) -> None:
    """Show the logins and groups a designer can name (ADR-0114)."""
    params = {"include_inactive": str(include_inactive).lower()}
    client.run(client.Get("directory", Directory, params), server)


@definitions.command("show", help=_("Show a deployed definition."))
def show_definition(definition_id: UUID, server: Server = None) -> None:
    """Show one version with its start rule and actors."""
    client.run(client.ShowDefinition(definition_id), server)


Limit = Annotated[int, typer.Option(min=1, max=200)]


@runs.command("start", help=_("Start a run from a deployed definition."))
def start_run(
    definition_id: UUID,
    data: Annotated[
        str | None,
        typer.Option(help=_("Kickoff values as a JSON object, for its start form.")),
    ] = None,
    name: Annotated[
        str | None,
        typer.Option(help=_("A name for the run, 1 to 120 characters.")),
    ] = None,
    idempotency_key: UUID | None = None,
    server: Server = None,
) -> None:
    """Start a run and show its progress."""
    try:
        body = StartRun.model_validate(
            {
                "definition_id": definition_id,
                "kickoff": json.loads(data or "{}"),
                "name": name,
            }
        )
    except ValueError:
        raise typer.BadParameter(_("--data must be a JSON object.")) from None
    client.run(client.RunChange("runs", body, idempotency_key or uuid4()), server)


@runs.command("rename", help=_("Give a run a new name. Only its starter may do so."))
def rename_run(
    run_id: UUID,
    name: Annotated[str, typer.Argument(help=_("The new name, 1 to 120 characters."))],
    idempotency_key: UUID | None = None,
    server: Server = None,
) -> None:
    """Rename a run and show it (its starter only)."""
    try:
        body = RenameRun.model_validate({"name": name})
    except ValueError:
        raise typer.BadParameter(
            _("Enter 1 to 120 characters that are not all blank."),
            param_hint="NAME",
        ) from None
    client.run(
        client.RunChange(f"runs/{run_id}/name", body, idempotency_key or uuid4()),
        server,
    )


@runs.command("list", help=_("List visible runs."))
def list_runs(
    limit: Limit = 50,
    cursor: str | None = None,
    team: Annotated[
        str | None, typer.Option(help=_("Only runs waiting on this group."))
    ] = None,
    archived: Annotated[
        bool, typer.Option(help=_("Show archived runs instead of the others."))
    ] = False,
    status: Annotated[
        list[RunStatus] | None,
        typer.Option(help=_("Only runs in this state. Repeat it for several.")),
    ] = None,
    server: Server = None,
) -> None:
    """Show one page of runs."""
    client.run(
        client.ListWork(
            "runs", limit, cursor, team=team, archived=archived, status=status or ()
        ),
        server,
    )


@runs.command("watch", help=_("Print a line each time one of your runs changes."))
def watch_runs(server: Server = None) -> None:
    """Follow change notices until interrupted."""
    client.run(client.Watch(), server)


@runs.command("show", help=_("Show a run’s progress."))
def show_run(run_id: UUID, server: Server = None) -> None:
    """Show the current state of a run."""
    client.run(client.Get(f"runs/{run_id}", RunView), server)


@runs.command("cancel", help=_("Stop a running run, with a recorded reason."))
def cancel_run(
    run_id: UUID,
    reason: Annotated[str, typer.Option(help=_("Why the run stops."))],
    idempotency_key: UUID | None = None,
    server: Server = None,
) -> None:
    """Cancel a run and show it (administrators only)."""
    try:
        body = CancelRun.model_validate({"reason": reason})
    except ValueError:
        raise typer.BadParameter(
            _("Enter 1 to 1024 characters that are not all blank."),
            param_hint="--reason",
        ) from None
    client.run(
        client.RunChange(f"runs/{run_id}/cancel", body, idempotency_key or uuid4()),
        server,
    )


@runs.command("revert", help=_("Send a run back to a finished step."))
def revert_run(
    run_id: UUID,
    step: Annotated[str, typer.Argument(help=_("The ID of the step to go back to."))],
    reason: Annotated[str, typer.Option(help=_("Why the run goes back."))],
    head_seq: Annotated[int, typer.Option(min=1)],
    idempotency_key: UUID | None = None,
    server: Server = None,
) -> None:
    """Send a run back and show it. `runs activations` shows the steps to choose."""
    try:
        body = RevertRun(target_step=step, reason=reason, head_seq=head_seq)
    except ValueError:
        raise typer.BadParameter(
            _("Enter 1 to 1024 characters that are not all blank."),
            param_hint="--reason",
        ) from None
    client.run(
        client.RunChange(f"runs/{run_id}/revert", body, idempotency_key or uuid4()),
        server,
    )


@runs.command("undo-revert", help=_("Undo the latest revert of a run."))
def undo_revert(
    run_id: UUID,
    head_seq: Annotated[int, typer.Option(min=1)],
    reason: Annotated[
        str | None,
        typer.Option(help=_("Needed if this sets work aside (administrators).")),
    ] = None,
    idempotency_key: UUID | None = None,
    server: Server = None,
) -> None:
    """Bring back what the latest revert undid, and show the run."""
    try:
        body = UndoRevert(head_seq=head_seq, reason=reason)
    except ValueError:
        raise typer.BadParameter(
            _("Enter 1 to 1024 characters that are not all blank."),
            param_hint="--reason",
        ) from None
    client.run(
        client.RunChange(
            f"runs/{run_id}/revert/undo", body, idempotency_key or uuid4()
        ),
        server,
    )


@runs.command(
    "archive", help=_("Archive a run that has ended, hiding it from the list.")
)
def archive_run(
    run_id: UUID,
    idempotency_key: UUID | None = None,
    server: Server = None,
) -> None:
    """Archive a completed or cancelled run and show it (administrators only)."""
    client.run(
        client.RunChange(f"runs/{run_id}/archive", None, idempotency_key or uuid4()),
        server,
    )


@runs.command("deliverables", help=_("Read the fields shared with you in a run."))
def run_deliverables(run_id: UUID, server: Server = None) -> None:
    """Show authorised fields by step."""
    client.run(client.Get(f"runs/{run_id}/deliverables", Deliverables), server)


@runs.command("replay", help=_("Compare a run with its recorded events."))
def replay_run(run_id: UUID, server: Server = None) -> None:
    """Report differences without modifying the run."""
    client.run(client.Get(f"runs/{run_id}/replay", ReplayReport), server)


@runs.command("activations", help=_("Show the finished, open and coming steps."))
def run_activations(run_id: UUID, server: Server = None) -> None:
    """Show how far a run is, and who has done or still has to do each step."""
    client.run(client.Get(f"runs/{run_id}/activations", RunProgress), server)


@runs.command("tasks", help=_("List the open tasks of a run and their assignees."))
def run_tasks(
    run_id: UUID, limit: Limit = 50, cursor: str | None = None, server: Server = None
) -> None:
    """Show one page of open tasks and their assignees (administrators, auditors)."""
    params = {"limit": str(limit)}
    if cursor is not None:
        params["cursor"] = str(cursor)
    client.run(client.Get(f"runs/{run_id}/tasks", RunTaskList, params), server)


@runs.command("events", help=_("List events for a run."))
def run_events(
    run_id: UUID,
    after_seq: Annotated[int, typer.Option(min=0)] = 0,
    limit: Limit = 50,
    server: Server = None,
) -> None:
    """Show one page of events in sequence order."""
    params = {"after_seq": str(after_seq), "limit": str(limit)}
    client.run(client.Get(f"runs/{run_id}/events", EventPage, params), server)


@activations.command("list", help=_("List the open votes that you may close."))
def list_open_votes(
    limit: Limit = 50, cursor: str | None = None, server: Server = None
) -> None:
    """Show one page of votes and how they stand, oldest first."""
    client.run(client.Get("activations", OpenVotePage, _page(limit, cursor)), server)


@activations.command("close", help=_("Close a vote with the answers it has."))
def close_vote(
    activation_id: UUID,
    head_seq: Annotated[int, typer.Option(min=1)],
    idempotency_key: UUID | None = None,
    server: Server = None,
) -> None:
    """Close the vote against the revision shown by activations list."""
    client.run(
        client.RunChange(
            f"activations/{activation_id}/close",
            CloseVote(head_seq=head_seq),
            idempotency_key or uuid4(),
        ),
        server,
    )


@tasks.command("list", help=_("List your waiting tasks."))
def list_tasks(
    limit: Limit = 50,
    cursor: str | None = None,
    run: UUID | None = None,
    server: Server = None,
) -> None:
    """Show one page of assigned tasks."""
    client.run(client.ListWork("tasks", limit, cursor, run), server)


@tasks.command("show", help=_("Show a task and its form."))
def show_task(task_id: UUID, server: Server = None) -> None:
    """Show the task and the current run revision."""
    client.run(client.Get(f"tasks/{task_id}", TaskView), server)


@tasks.command("submit", help=_("Submit work for a task."))
def submit_task(
    task_id: UUID,
    head_seq: Annotated[int, typer.Option(min=1)],
    data: str = "{}",
    choice: Annotated[
        Vote, typer.Option(help=_("Use veto to block the step, or note to abstain."))
    ] = Vote.COUNT,
    reason: Annotated[
        str | None,
        typer.Option(
            help=_(
                "Why you block or abstain. Otherwise records a proxy submission for the "
                "assignee (administrators only)."
            )
        ),
    ] = None,
    idempotency_key: UUID | None = None,
    server: Server = None,
) -> None:
    """Submit form values against the revision shown by tasks show."""
    try:
        values = TypeAdapter(dict[str, object]).validate_json(data)
    except ValidationError:
        raise typer.BadParameter(
            _("Enter a JSON object."), param_hint="--data"
        ) from None
    body = Submission(head_seq=head_seq, choice=choice, data=values, reason=reason)
    client.run(
        client.RunChange(
            f"tasks/{task_id}/submissions", body, idempotency_key or uuid4()
        ),
        server,
    )


@system_events.command("list", help=_("List privileged actions, newest first."))
def list_events(
    limit: Annotated[int, typer.Option(min=1, max=200)] = 50,
    cursor: UUID | None = None,
    server: Server = None,
) -> None:
    """Show one page of the administrator audit log."""
    client.run(client.ListEvents(limit, cursor), server)


@sessions.command("revoke", help=_("Revoke all open sessions for a user."))
def revoke(
    user_id: UUID,
    reason: Annotated[str, typer.Option("--reason")],
    server: Server = None,
    idempotency_key: Annotated[str | None, typer.Option("--idempotency-key")] = None,
) -> None:
    """Print the number revoked by the original request."""
    client.run(client.Revoke(user_id, reason, idempotency_key or str(uuid4())), server)


def _page(limit: int, cursor: str | None) -> dict[str, str]:
    return {"limit": str(limit)} | ({} if cursor is None else {"cursor": cursor})


@webhooks.command("list", help=_("List webhooks and the definitions that use them."))
def list_webhooks(
    limit: Limit = 50, cursor: str | None = None, server: Server = None
) -> None:
    """Print one page of webhooks. Never shows secrets."""
    client.run(client.Get("webhooks", WebhookList, _page(limit, cursor)), server)


@webhooks.command(
    "declared", help=_("List the webhooks that definitions name, and missing ones.")
)
def list_declared_webhooks(
    limit: Limit = 50, cursor: str | None = None, server: Server = None
) -> None:
    """Print one page of declared names. An `unbound` name has no webhook."""
    client.run(
        client.Get(
            "webhook-declarations", WebhookDeclarationList, _page(limit, cursor)
        ),
        server,
    )


@webhooks.command("show", help=_("Show one webhook, without its secrets."))
def show_webhook(name: str, server: Server = None) -> None:
    """Print one webhook and the definitions that use it."""
    client.run(client.Get(f"webhooks/{quote(name, safe='')}", WebhookView), server)


Description = Annotated[
    str | None, typer.Option("--description", help=_("What the webhook is for."))
]
OnlyFor = Annotated[
    str | None,
    typer.Option("--only-for", help=_("The only definition that may use it.")),
]
Bearer = Annotated[
    bool, typer.Option("--bearer", help=_("Ask for a bearer token to send."))
]
PlainHeaders = Annotated[
    list[str] | None, typer.Option("--header", help=_("A header, as NAME=VALUE."))
]
SecretHeaders = Annotated[
    list[str] | None,
    typer.Option("--secret-header", help=_("Ask for the value of this header.")),
]
PlainQuery = Annotated[
    list[str] | None,
    typer.Option("--query", help=_("A query parameter, as NAME=VALUE.")),
]
SecretQuery = Annotated[
    list[str] | None,
    typer.Option(
        "--secret-query", help=_("Ask for the value of this query parameter.")
    ),
]
Parameters = dict[str, dict[str, object] | None]


def _ask(name: str) -> str:
    """Prompt for a secret, so it stays out of the shell history."""
    secret: str = typer.prompt(name, hide_input=True, err=True)
    return secret


def _parameters(plain: list[str] | None, secret: list[str] | None) -> Parameters:
    """Read NAME=VALUE pairs, and prompt for the value of each secret name."""
    items: Parameters = {}
    for pair in plain or []:
        name, separator, value = pair.partition("=")
        if not separator:
            raise typer.BadParameter(_("Use NAME=VALUE."))
        items[name] = {"value": value, "secret": False}
    for name in secret or []:
        items[name] = {"value": _ask(name), "secret": True}
    return items


def _lower(headers: Parameters) -> Parameters:
    """Match the lower-case header names that the server stores."""
    return {name.lower(): value for name, value in headers.items()}


@webhooks.command("create", help=_("Create a webhook. Prints its secret once."))
def create_webhook(
    name: str,
    url: Annotated[str, typer.Option("--url")],
    description: Description = None,
    only_for: OnlyFor = None,
    bearer: Bearer = False,
    header: PlainHeaders = None,
    secret_header: SecretHeaders = None,
    query: PlainQuery = None,
    secret_query: SecretQuery = None,
    server: Server = None,
) -> None:
    """Create a webhook and print its signing secret."""
    client.run(
        client.SaveWebhook(
            name,
            create=True,
            settings={
                "url": url,
                "description": description or "",
                "process": only_for,
            },
            bearer={"value": _ask(_("Bearer token"))} if bearer else None,
            headers=_lower(_parameters(header, secret_header)),
            query=_parameters(query, secret_query),
        ),
        server,
    )


@webhooks.command("change", help=_("Change the given settings of a webhook."))
def change_webhook(
    name: str,
    url: Annotated[str | None, typer.Option("--url")] = None,
    description: Description = None,
    only_for: OnlyFor = None,
    shared: Annotated[
        bool, typer.Option("--shared", help=_("Let every definition use it."))
    ] = False,
    bearer: Bearer = False,
    no_bearer: Annotated[
        bool, typer.Option("--no-bearer", help=_("Remove the bearer token."))
    ] = False,
    header: PlainHeaders = None,
    secret_header: SecretHeaders = None,
    remove_header: Annotated[list[str] | None, typer.Option("--remove-header")] = None,
    query: PlainQuery = None,
    secret_query: SecretQuery = None,
    remove_query: Annotated[list[str] | None, typer.Option("--remove-query")] = None,
    server: Server = None,
) -> None:
    """Keep every setting that is not given."""
    if (only_for is not None and shared) or (bearer and no_bearer):
        raise typer.BadParameter(_("These options contradict each other."))
    given: dict[str, object] = {"url": url, "description": description}
    settings = {key: value for key, value in given.items() if value is not None}
    if only_for is not None or shared:
        settings["process"] = only_for
    token: dict[str, str] | Literal["keep"] | None = None if no_bearer else "keep"
    if bearer:
        token = {"value": _ask(_("Bearer token"))}
    removed: Parameters = dict.fromkeys(remove_header or [])
    dropped: Parameters = dict.fromkeys(remove_query or [])
    client.run(
        client.SaveWebhook(
            name,
            create=False,
            settings=settings,
            bearer=token,
            headers=_lower(removed | _parameters(header, secret_header)),
            query=dropped | _parameters(query, secret_query),
        ),
        server,
    )


@webhooks.command("delete", help=_("Delete a webhook and its secrets."))
def delete_webhook(name: str, server: Server = None) -> None:
    """Delete a webhook. Matching events then record `unbound`."""
    client.run(client.DeleteWebhook(name), server)


@admin.command(
    "bootstrap", help=_("Create the first local administrator on the server.")
)
def bootstrap_admin(
    username: Annotated[str, typer.Argument(help=_("Local username"))],
) -> None:
    """Prompt for a password and report the new user ID after commit."""
    if not username.strip() or username != username.strip():
        raise typer.BadParameter(
            _("Enter a username without leading or trailing spaces.")
        )
    try:
        minimum = AuthSettings().auth.password_min_length
    except ValidationError:
        typer.echo(
            _("Invalid password minimum. Check PROZESSWERK_AUTH__PASSWORD_MIN_LENGTH."),
            err=True,
        )
        raise typer.Exit(1) from None
    password = typer.prompt(
        _("Password"),
        hide_input=True,
        confirmation_prompt=_("Repeat password"),
        err=True,
    )
    try:
        LocalCredentials(username=username, password=password)
    except ValidationError:
        raise typer.BadParameter(
            _("Username or password exceeds the login limits.")
        ) from None
    if len(password) < minimum:
        raise typer.BadParameter(
            _("The password must have at least {minimum} characters.").format(
                minimum=minimum
            )
        )
    try:
        engine = database_engine()
        try:
            with Session(engine) as session, session.begin():
                user_id = bootstrap(session, username, password, at=datetime.now(UTC))
        finally:
            engine.dispose()
    except AdministratorExists:
        typer.echo(_("An administrator already exists."), err=True)
    except UsernameTaken:
        typer.echo(_("That local username is already in use."), err=True)
    except (ValidationError, SQLAlchemyError, ValueError):
        typer.echo(
            _(
                "Bootstrap failed. Check the database settings, migrations and permissions."
            ),
            err=True,
        )
    else:
        typer.echo(str(user_id))
        return
    raise typer.Exit(1)
