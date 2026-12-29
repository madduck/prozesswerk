"""The environment variables of the server, and the settings they fill (ADR-0136)."""

import json
import os
from typing import Any

from pydantic_settings import SettingsError

VARIABLES = {
    "PROZESSWERK_SESSION_SIGNING_KEY": ("session", "signing_key"),
    "PROZESSWERK_SESSION_TTL": ("session", "session_ttl"),
    "PROZESSWERK_AUTH_ENABLED": ("auth", "local_enabled"),
    "PROZESSWERK_AUTH_LIMITS": ("auth", "limits"),
    "PROZESSWERK_AUTH_LIMITS__PER_USERNAME": ("auth", "limits", "per_username"),
    "PROZESSWERK_AUTH_LIMITS__PER_IP": ("auth", "limits", "per_ip"),
    "PROZESSWERK_AUTH_LIMITS__WINDOW": ("auth", "limits", "window"),
    "PROZESSWERK_AUTH_PASSWORD_MIN_LENGTH": ("auth", "password_min_length"),
    "PROZESSWERK_BROWSER_ORIGINS": ("auth", "browser_origins"),
    "PROZESSWERK_WEBSOCKET_ORIGINS": ("auth", "websocket_origins"),
    "PROZESSWERK_OIDC_ISSUER": ("federation", "provider", "issuer"),
    "PROZESSWERK_OIDC_CLIENT_ID": ("federation", "provider", "client_id"),
    "PROZESSWERK_OIDC_CLIENT_SECRET": ("federation", "provider", "client_secret"),
    "PROZESSWERK_OIDC_SCOPE": ("federation", "provider", "scope"),
    "PROZESSWERK_OIDC_ACTIVE_KEY": ("federation", "keys", "active"),
    "PROZESSWERK_OIDC_KEYS": ("federation", "keys", "keys"),
    "PROZESSWERK_OIDC_GROUPS_CLAIM": ("federation", "groups", "groups_claim"),
    "PROZESSWERK_OIDC_AUTOCREATE_GROUPS": ("federation", "groups", "autocreate_groups"),
    "PROZESSWERK_WEBHOOKS_ACTIVE_KEY": ("secrets", "active"),
    "PROZESSWERK_WEBHOOKS_KEYS": ("secrets", "keys"),
    "PROZESSWERK_CLEANUP__IDEMPOTENCY_RETENTION": ("cleanup", "idempotency_retention"),
}
_JSON = {
    "PROZESSWERK_AUTH_LIMITS",
    "PROZESSWERK_BROWSER_ORIGINS",
    "PROZESSWERK_WEBSOCKET_ORIGINS",
    "PROZESSWERK_OIDC_KEYS",
    "PROZESSWERK_WEBHOOKS_KEYS",
}


def read_section(section: str) -> dict[str, Any]:
    """Collect the variables of one section, nested as its settings model expects.

    Raises:
        SettingsError: A value is not the JSON that its variable requires. The error
            names the variable and never the value.
    """
    values: dict[str, Any] = {}
    for name, path in VARIABLES.items():
        text = os.environ.get(name)
        if path[0] != section or text is None:
            continue
        try:
            node = values
            for part in path[1:-1]:
                node = node.setdefault(part, {})
            node[path[-1]] = json.loads(text) if name in _JSON else text
        except (AttributeError, TypeError, ValueError):
            raise SettingsError(name) from None
    return values
