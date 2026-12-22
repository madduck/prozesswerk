"""Refuse webhook targets that are not globally routable (T-21, ADR-0093)."""

import socket
from collections.abc import Callable
from ipaddress import IPv4Address, IPv6Address, ip_address

Resolver = Callable[[str], list[str]]


class UnsafeTarget(Exception):
    """A host name is unresolvable, or one of its addresses is not public."""


def system_resolver(host: str) -> list[str]:
    """Return the addresses the operating system gives for a host name."""
    return [
        str(info[4][0]) for info in socket.getaddrinfo(host, None, socket.AF_UNSPEC)
    ]


def _public(address: str) -> bool:
    parsed: IPv4Address | IPv6Address = ip_address(address)
    if isinstance(parsed, IPv6Address) and parsed.ipv4_mapped is not None:
        parsed = parsed.ipv4_mapped
    return parsed.is_global


def public_addresses(host: str, resolve: Resolver) -> list[str]:
    """Resolve a host and return its addresses, refusing any that are not public.

    An IP literal is checked without resolution. A name must resolve, and every
    address it resolves to must be public, so a mixed answer is refused.

    Raises:
        UnsafeTarget: The name does not resolve, or an address is not public.
    """
    try:
        addresses = [host] if _literal(host) else resolve(host)
        public = all(_public(address) for address in addresses)
    except (OSError, ValueError) as error:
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
