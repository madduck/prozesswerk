"""Classify webhook targets from injected answers, without any network (T-21)."""

import socket

import pytest

from prozesswerk.config.dev import ALLOW_HTTP_LOCALHOST
from prozesswerk.notifications.targets import (
    Unresolvable,
    UnsafeTarget,
    public_addresses,
    system_resolver,
)

# A globally routable address, used only as a value. Nothing connects to it.
_PUBLIC = "93.184.216.34"


@pytest.mark.parametrize(
    "addresses",
    [
        [_PUBLIC],
        ["2606:2800:220:1:248:1893:25c8:1946"],
        ["::ffff:93.184.216.34"],
        [_PUBLIC, "2606:2800:220:1:248:1893:25c8:1946"],
    ],
)
def test_public_names_are_allowed(addresses: list[str]) -> None:
    resolved = public_addresses("example.org", lambda host: addresses)
    assert resolved == addresses


@pytest.mark.parametrize(
    "addresses",
    [
        ["10.0.0.5"],
        ["127.0.0.1"],
        ["169.254.169.254"],
        ["0.0.0.0"],
        ["100.64.0.1"],
        ["::1"],
        ["fe80::1"],
        ["fc00::1"],
        ["::ffff:127.0.0.1"],
        ["::ffff:10.0.0.5"],
        [_PUBLIC, "10.0.0.5"],
        ["not-an-address"],
        [],
    ],
)
def test_private_loopback_and_link_local_names_are_refused(
    addresses: list[str],
) -> None:
    with pytest.raises(UnsafeTarget) as refused:
        public_addresses("internal.example.org", lambda host: addresses)
    assert not isinstance(refused.value, Unresolvable)


@pytest.mark.parametrize(
    "error",
    [
        socket.gaierror(socket.EAI_NONAME, "name not known"),
        socket.gaierror(socket.EAI_AGAIN, "temporary failure"),
        TimeoutError("lookup timed out"),
    ],
)
def test_failed_lookup_is_reported_as_unresolvable(error: OSError) -> None:
    def fail(host: str) -> list[str]:
        raise error

    with pytest.raises(Unresolvable):
        public_addresses("missing.example.org", fail)


def test_invalid_name_is_refused() -> None:
    def fail(host: str) -> list[str]:
        raise UnicodeError(host)

    with pytest.raises(UnsafeTarget):
        public_addresses("ÿÿ", fail)


@pytest.mark.parametrize(
    ("host", "allowed"),
    [(_PUBLIC, True), ("127.0.0.1", False), ("[::1]", False)],
)
def test_ip_literals_are_checked_without_resolution(host: str, allowed: bool) -> None:
    def never(name: str) -> list[str]:
        raise AssertionError(f"resolved {name}")

    literal = host.strip("[]")
    if allowed:
        assert public_addresses(literal, never) == [literal]
    else:
        with pytest.raises(UnsafeTarget):
            public_addresses(literal, never)


def test_system_resolver_answers_for_localhost() -> None:
    answers = system_resolver("localhost")
    assert answers
    assert all(address in {"127.0.0.1", "::1"} for address in answers)


@pytest.mark.parametrize(
    "addresses",
    [["127.0.0.1"], ["::1"], ["::ffff:127.0.0.1"], ["127.0.0.1", "::1"]],
)
def test_loopback_names_are_allowed_with_the_dev_flag(
    monkeypatch: pytest.MonkeyPatch, addresses: list[str]
) -> None:
    monkeypatch.setenv(ALLOW_HTTP_LOCALHOST, "1")
    assert public_addresses("localhost", lambda host: addresses) == addresses


@pytest.mark.parametrize(
    "addresses",
    [
        ["10.0.0.5"],
        ["169.254.169.254"],
        ["0.0.0.0"],
        ["100.64.0.1"],
        ["fe80::1"],
        ["fc00::1"],
        ["::ffff:10.0.0.5"],
        ["127.0.0.1", "10.0.0.5"],
    ],
)
def test_private_and_link_local_names_stay_refused_with_the_dev_flag(
    monkeypatch: pytest.MonkeyPatch, addresses: list[str]
) -> None:
    monkeypatch.setenv(ALLOW_HTTP_LOCALHOST, "1")
    with pytest.raises(UnsafeTarget):
        public_addresses("internal.example.org", lambda host: addresses)


@pytest.mark.parametrize(
    ("literal", "allowed"),
    [("127.0.0.1", True), ("::1", True), ("10.0.0.5", False)],
)
def test_ip_literals_with_the_dev_flag(
    monkeypatch: pytest.MonkeyPatch, literal: str, allowed: bool
) -> None:
    monkeypatch.setenv(ALLOW_HTTP_LOCALHOST, "1")

    def never(name: str) -> list[str]:
        raise AssertionError(f"resolved {name}")

    if allowed:
        assert public_addresses(literal, never) == [literal]
    else:
        with pytest.raises(UnsafeTarget):
            public_addresses(literal, never)
