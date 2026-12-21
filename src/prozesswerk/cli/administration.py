"""Manage users and groups through the authenticated API."""

from gettext import gettext as _
from typing import Annotated
from urllib.parse import quote
from uuid import UUID, uuid4

import typer
from pydantic import ValidationError

from ..api.admin_schemas import (
    CreateGroup,
    DisplayNameChange,
    GroupPage,
    PasswordChange,
    UserPage,
)
from ..api.schemas import LocalCredentials
from . import client

users = typer.Typer(no_args_is_help=True, help=_("Manage local user accounts."))
groups = typer.Typer(
    no_args_is_help=True, help=_("Manage groups and their memberships.")
)
Server = Annotated[
    str | None,
    typer.Option("--server", help=_("Server URL (HTTPS, or HTTP for localhost)")),
]
Limit = Annotated[int, typer.Option(min=1, max=200)]


@users.command("create", help=_("Create a local account."))
def create_user(
    username: str, idempotency_key: UUID | None = None, server: Server = None
) -> None:
    """Prompt twice without displaying the password."""
    password = typer.prompt(
        _("Password"),
        hide_input=True,
        confirmation_prompt=_("Repeat password"),
        err=True,
    )
    try:
        body = LocalCredentials(username=username, password=password)
    except ValidationError:
        raise typer.BadParameter(_("Invalid username or password.")) from None
    client.run(client.Create(body, idempotency_key or uuid4()), server)


def _group(name: str) -> CreateGroup:
    try:
        return CreateGroup(name=name)
    except ValidationError:
        raise typer.BadParameter(_("Invalid group name.")) from None


@groups.command("create", help=_("Create a group."))
def create_group(
    name: str, idempotency_key: UUID | None = None, server: Server = None
) -> None:
    """Create a named group."""
    client.run(client.Create(_group(name), idempotency_key or uuid4()), server)


def _params(limit: int, cursor: UUID | None) -> dict[str, str]:
    params = {"limit": str(limit)}
    if cursor is not None:
        params["cursor"] = str(cursor)
    return params


@users.command("list", help=_("List users."))
def list_users(
    limit: Limit = 50, cursor: UUID | None = None, server: Server = None
) -> None:
    """Show one page of accounts."""
    client.run(client.Get("users", UserPage, _params(limit, cursor)), server)


@users.command("deactivate", help=_("Deactivate an account and end its sessions."))
def deactivate_user(
    user_id: UUID,
    reason: Annotated[str, typer.Option("--reason")],
    idempotency_key: UUID | None = None,
    server: Server = None,
) -> None:
    """Print whether the account changed."""
    client.run(
        client.Deactivate(user_id, reason, str(idempotency_key or uuid4())), server
    )


@users.command("reactivate", help=_("Allow a deactivated account to sign in again."))
def reactivate_user(
    user_id: UUID, idempotency_key: UUID | None = None, server: Server = None
) -> None:
    """Print nothing on success; sessions ended by deactivation stay ended."""
    client.run(client.Reactivate(user_id, str(idempotency_key or uuid4())), server)


@users.command("set-display-name", help=_("Change a local account’s display name."))
def set_display_name(
    user_id: UUID,
    name: str,
    idempotency_key: UUID | None = None,
    server: Server = None,
) -> None:
    """Check the name locally, then let the server trim and store it."""
    try:
        DisplayNameChange(display_name=name)
    except ValidationError:
        raise typer.BadParameter(_("Invalid display name.")) from None
    client.run(
        client.SetDisplayName(user_id, name, str(idempotency_key or uuid4())), server
    )


@users.command("set-password", help=_("Set a local account’s password."))
def set_password(
    user_id: UUID,
    current: Annotated[
        bool,
        typer.Option(help=_("Prompt for your current password (your own account).")),
    ] = False,
    idempotency_key: UUID | None = None,
    server: Server = None,
) -> None:
    """Prompt for the passwords without displaying them."""
    current_password = (
        typer.prompt(_("Current password"), hide_input=True, err=True)
        if current
        else None
    )
    password = typer.prompt(
        _("New password"),
        hide_input=True,
        confirmation_prompt=_("Repeat new password"),
        err=True,
    )
    try:
        PasswordChange(password=password, current_password=current_password)
    except ValidationError:
        raise typer.BadParameter(_("Invalid password.")) from None
    client.run(
        client.SetPassword(
            user_id, password, current_password, str(idempotency_key or uuid4())
        ),
        server,
    )


@groups.command("list", help=_("List groups."))
def list_groups(
    limit: Limit = 50, cursor: UUID | None = None, server: Server = None
) -> None:
    """Show one page of groups."""
    client.run(client.Get("groups", GroupPage, _params(limit, cursor)), server)


def _membership(user_id: UUID, group: str) -> str:
    return f"users/{user_id}/local-groups/{quote(_group(group).name, safe='')}"


@groups.command(help=_("Add a user to a group locally."))
def add(user_id: UUID, group: str, server: Server = None) -> None:
    """Grant local membership."""
    client.run(client.Membership("PUT", _membership(user_id, group)), server)


@groups.command(help=_("Delete a group that no deployed definition names."))
def delete(name: str, server: Server = None) -> None:
    """Delete the group and its memberships (ADR-0084)."""
    client.run(
        client.Membership("DELETE", f"groups/{quote(_group(name).name, safe='')}"),
        server,
    )


@groups.command(help=_("Remove a user’s local group membership."))
def remove(user_id: UUID, group: str, server: Server = None) -> None:
    """Remove only local membership."""
    client.run(client.Membership("DELETE", _membership(user_id, group)), server)
