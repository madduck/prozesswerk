"""Expose the configured application to the FastAPI CLI."""

from gettext import gettext as _
from logging import getLogger

from pydantic import ValidationError
from pydantic_settings import SettingsError

from prozesswerk.api.server import create_server
from prozesswerk.config.environment import VARIABLES

try:
    app = create_server()
except ValidationError as exc:
    messages = []
    for error in exc.errors(
        include_input=False, include_context=False, include_url=False
    ):
        path = tuple(part for part in error["loc"] if isinstance(part, str))
        kind = error["type"]
        if path[:2] == ("federation", "keys") or path[:1] == ("secrets",):
            ring = (
                ("PROZESSWERK_WEBHOOKS_ACTIVE_KEY", "PROZESSWERK_WEBHOOKS_KEYS")
                if path[0] == "secrets"
                else ("PROZESSWERK_OIDC_ACTIVE_KEY", "PROZESSWERK_OIDC_KEYS")
            )
            messages.append(
                _(
                    "Check {active} and {keys}. "
                    "With several keys, name the active one. Each encryption key must be valid base64 "
                    "and decode to exactly 32 bytes."
                ).format(active=ring[0], keys=ring[1])
            )
            continue
        setting = next(
            (
                name
                for name, target in VARIABLES.items()
                if path[: len(target)] == target
            ),
            "PROZESSWERK_" + "_".join(path).upper(),
        )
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
            "Nobody can sign in. Set PROZESSWERK_LOCALAUTH_ENABLED=true, or configure "
            "OIDC."
        )
    ) from None

# Uvicorn's access log includes OIDC callback query strings.
getLogger("uvicorn.access").addFilter(lambda _: False)
