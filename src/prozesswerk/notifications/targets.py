"""Refuse webhook targets that are not globally routable (T-21, ADR-0093).

Loopback is also allowed while the development flag is on (ADR-0095).
"""

import socket
from collections.abc import Callable
from ipaddress import IPv4Address, IPv6Address, ip_address

from ..config.dev import allow_http_localhost

Resolver = Callable[[str], list[str]]


class UnsafeTarget(Exception):
    """A host name is unresolvable, or one of its addresses is not public."""


class Unresolvable(UnsafeTarget):
    """A host name could not be looked up. A later lookup may succeed."""


def system_resolver(host: str) -> list[str]:
    """Return the addresses the operating system gives for a host name."""
    return [
        str(info[4][0]) for info in socket.getaddrinfo(host, None, socket.AF_UNSPEC)
    ]


def _public(address: str) -> bool:
    parsed: IPv4Address | IPv6Address = ip_address(address)
    if isinstance(parsed, IPv6Address) and parsed.ipv4_mapped is not None:
        parsed = parsed.ipv4_mapped
    return parsed.is_global or (allow_http_localhost() and parsed.is_loopback)


def public_addresses(host: str, resolve: Resolver) -> list[str]:
    """Resolve a host and return its addresses, refusing any that are not public.

    An IP literal is checked without resolution. A name must resolve, and every
    address it resolves to must be public, so a mixed answer is refused. With the
    development flag on, loopback counts as public.

    Raises:
        Unresolvable: The lookup failed, for example with no such name or a
            timeout.
        UnsafeTarget: The name is malformed, or an address is not public.
    """
    try:
        addresses = [host] if _literal(host) else resolve(host)
        public = all(_public(address) for address in addresses)
    except OSError as error:
        raise Unresolvable(host) from error
    except ValueError as error:
        raise UnsafeTarget(host) from error
    if not addresses or not public:
        raise UnsafeTarget(host)
    return addresses


def _literal(host: str) -> bool:
    try:
        ip_address(host)
    except ValueError:
        return False
    return True
