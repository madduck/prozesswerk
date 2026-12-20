"""Scan attachment bytes with a clamd daemon over its INSTREAM protocol (ADR-0081)."""

import re
import socket
import struct
from typing import BinaryIO

CHUNK = 64 * 1024
REPLY_LIMIT = 4096
_FOUND = re.compile(r"stream: (.+) FOUND")


class ScannerUnavailable(Exception):
    """The scanner could not give a verdict, so the file must not be accepted."""


def scan(address: str, source: BinaryIO, timeout: float) -> str | None:
    """Return None for clean content, or the signature name when it is infected.

    The address is a Unix socket path when it starts with `/`, else `host:port`.
    Any failure, including a reply the engine does not recognise, raises
    `ScannerUnavailable`.
    """
    target: str | tuple[str, int]
    if address.startswith("/"):
        family, target = socket.AF_UNIX, address
    else:
        host, _, port = address.rpartition(":")
        family, target = socket.AF_INET, (host, int(port))
    try:
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(target)
            sock.sendall(b"zINSTREAM\0")
            while chunk := source.read(CHUNK):
                sock.sendall(struct.pack("!I", len(chunk)) + chunk)
            sock.sendall(struct.pack("!I", 0))
            reply = _read_reply(sock)
    except OSError as error:
        raise ScannerUnavailable from error
    if reply == "stream: OK":
        return None
    if found := _FOUND.fullmatch(reply):
        return found.group(1)
    raise ScannerUnavailable


def _read_reply(sock: socket.socket) -> str:
    """Read one NUL-terminated reply, refusing replies that never end."""
    data = b""
    while not data.endswith(b"\0"):
        part = sock.recv(256)
        if not part or len(data) > REPLY_LIMIT:
            raise ScannerUnavailable
        data += part
    return data.rstrip(b"\0").decode(errors="replace")
