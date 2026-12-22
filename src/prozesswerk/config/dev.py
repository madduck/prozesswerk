"""Development-only switch for plain HTTP on localhost and loopback targets."""

import os

ALLOW_HTTP_LOCALHOST = "PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST"
_TRUTHY = frozenset({"1", "true", "yes", "on"})


def allow_http_localhost() -> bool:
    """Return whether the development flag is on (ADR-0095).

    Only `1`, `true`, `yes` and `on` enable it, in any case. Every other value,
    including an empty one, is off.
    """
    return os.environ.get(ALLOW_HTTP_LOCALHOST, "").lower() in _TRUTHY
