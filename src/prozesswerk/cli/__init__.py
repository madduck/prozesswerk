"""Command-line entry point for prozesswerk."""

from datetime import UTC, datetime
from gettext import gettext as _
from typing import Annotated
from uuid import UUID, uuid4

import typer
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session

from ..api.schemas import LocalCredentials
from ..auth.bootstrap import AdministratorExists, UsernameTaken, bootstrap
from ..db.engine import database_engine
from . import client

app = typer.Typer(no_args_is_help=True)
admin = typer.Typer(no_args_is_help=True)
app.add_typer(admin, name="admin")
sessions = typer.Typer(no_args_is_help=True)
app.add_typer(sessions, name="sessions")
system_events = typer.Typer(no_args_is_help=True)
app.add_typer(system_events, name="system-events")


Server = Annotated[str | None, typer.Option("--server", help=_("HTTPS server origin"))]


@app.command(help=_("Sign in with a device code or a local account."))
def login(
    local: Annotated[
        str | None, typer.Option("--local", help=_("Local username"))
    ] = None,
    server: Server = None,
) -> None:
    """Store only the rotating engine refresh token."""
    client.run("login", server, username=local)


@app.command(help=_("Show the current user and groups."))
def whoami(server: Server = None) -> None:
    """Fetch current grants from the server."""
    client.run("whoami", server)


@app.command(help=_("End this session and remove its local token."))
def logout(server: Server = None) -> None:
    """Revoke the current session over HTTP."""
    client.run("logout", server)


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
