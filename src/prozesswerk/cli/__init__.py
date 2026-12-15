"""Command-line entry point for prozesswerk."""

from datetime import UTC, datetime
from gettext import gettext as _
from typing import Annotated

import typer
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session

from ..auth.bootstrap import AdministratorExists, UsernameTaken, bootstrap
from ..db.engine import database_engine

app = typer.Typer(no_args_is_help=True)
admin = typer.Typer(no_args_is_help=True)
app.add_typer(admin, name="admin")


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
