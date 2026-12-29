"""Expose the configured application to the FastAPI CLI."""

from gettext import gettext as _
from logging import getLogger

from pydantic import ValidationError
from pydantic_settings import SettingsError

from prozesswerk.api.server import create_server

try:
    app = create_server()
except ValidationError as exc:
    messages = []
    for error in exc.errors(
        include_input=False, include_context=False, include_url=False
    ):
        path = tuple(part for part in error["loc"] if isinstance(part, str))
        kind = error["type"]
        if path == ("database_url",) and kind == "missing":
            messages.append(
                _(
                    "The database URL is missing. Set PROZESSWERK_DATABASE_URL to a PostgreSQL "
                    "URL starting with postgresql+psycopg://."
                )
            )
            continue
        if path[:2] == ("federation", "keys") or path[:1] == ("secrets",):
            ring = (
                ("PROZESSWERK_WEBHOOKS_ACTIVE_KEY", "PROZESSWERK_WEBHOOKS_KEYS")
                if path[0] == "secrets"
                else ("PROZESSWERK_OIDC_ACTIVE_KEY", "PROZESSWERK_OIDC_KEYS")
            )
            messages.append(
                _(
                    "Check {active} and {keys}. "
                    "The active key must exist. Each encryption key must be valid base64 "
                    "and decode to exactly 32 bytes."
                ).format(active=ring[0], keys=ring[1])
            )
            continue
        if path == ("session",) and kind == "missing":
            path = ("session", "signing_key")
        if kind == "extra_forbidden":
            path = path[:-1]
        if path[:1] == ("federation",):
            path = (f"oidc_{path[-1]}",)
        setting = "PROZESSWERK_" + "__".join(path).upper()
        message = (
            _("Missing server setting. Set {setting}.")
            if kind == "missing"
            else _("Invalid server setting. Check {setting}.")
        )
        messages.append(message.format(setting=setting))
    raise SystemExit("\n".join(dict.fromkeys(messages))) from None
except SettingsError:
    raise SystemExit(
        _(
            "Cannot read server settings. Check the format of your PROZESSWERK_ environment variables."
        )
    ) from None
except ValueError:
    # Only create_app raises a plain ValueError; config errors are ValidationError.
    raise SystemExit(
        _(
            "Missing server setting. Local login needs PROZESSWERK_AUTH__LIMITS. "
            "Without local login, configure OIDC."
        )
    ) from None

# Uvicorn's access log includes OIDC callback query strings.
getLogger("uvicorn.access").addFilter(lambda _: False)
