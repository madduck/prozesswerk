"""Store and scan attachment bytes without a database (ADR-0081)."""

import socket
import socketserver
import threading
from collections.abc import Iterator
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from prozesswerk.attachments.scanner import ScannerUnavailable, scan
from prozesswerk.attachments.store import IntegrityError, LocalStore, TooLarge
from prozesswerk.config.attachments import AttachmentConfig, ClamdScanner

EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!"


class FakeClamd(socketserver.StreamRequestHandler):
    """Answer INSTREAM like clamd: FOUND for the EICAR marker, OK otherwise."""

    def handle(self) -> None:
        assert self.rfile.read(len(b"zINSTREAM\0")) == b"zINSTREAM\0"
        data = b""
        while (size := int.from_bytes(self.rfile.read(4), "big")) > 0:
            data += self.rfile.read(size)
        if EICAR in data:
            reply = b"stream: Eicar-Test-Signature FOUND\0"
        else:
            reply = b"stream: OK\0"
        self.wfile.write(reply)


class SilentClamd(socketserver.StreamRequestHandler):
    """Accept the connection and never answer."""

    def handle(self) -> None:
        self.rfile.read()


@pytest.fixture
def clamd_tcp() -> Iterator[str]:
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), FakeClamd)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def clamd_socket(tmp_path: Path) -> Iterator[str]:
    path = str(tmp_path / "clamd.sock")
    server = socketserver.ThreadingUnixStreamServer(path, FakeClamd)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield path
    server.shutdown()
    server.server_close()


def _config(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"store_root": "/tmp/unused", "scanner": "none"}
    return base | overrides


def test_config_requires_an_explicit_scanner() -> None:
    with pytest.raises(ValidationError):
        AttachmentConfig(store_root=Path("/tmp/unused"))  # type: ignore[call-arg]


def test_config_accepts_explicit_opt_out_and_defaults() -> None:
    config = AttachmentConfig(**_config())
    assert config.scanner == "none"
    assert config.max_file_bytes == 25 * 1024 * 1024


@pytest.mark.parametrize("address", ["127.0.0.1:3310", "/run/clamav/clamd.sock"])
def test_config_accepts_tcp_and_socket_addresses(address: str) -> None:
    config = AttachmentConfig(**_config(scanner={"clamd": address}))
    assert isinstance(config.scanner, ClamdScanner)
    assert config.scanner.clamd == address
    assert config.scanner.timeout == timedelta(seconds=30)


@pytest.mark.parametrize("address", ["clamd", "127.0.0.1:", "127.0.0.1:0", "x:70000"])
def test_config_rejects_bad_clamd_addresses(address: str) -> None:
    with pytest.raises(ValidationError):
        AttachmentConfig(**_config(scanner={"clamd": address}))


def test_store_names_files_by_digest_and_counts_bytes(tmp_path: Path) -> None:
    store = LocalStore(tmp_path, max_bytes=100)
    stored = store.put(BytesIO(b"hello"))
    assert stored.digest == (
        "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    )
    assert stored.size == 5
    assert b"".join(store.read(stored.digest)) == b"hello"


def test_store_shares_identical_content(tmp_path: Path) -> None:
    store = LocalStore(tmp_path, max_bytes=100)
    first = store.put(BytesIO(b"same"))
    second = store.put(BytesIO(b"same"))
    assert first == second
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == [
        tmp_path / first.digest[:2] / first.digest
    ]


def test_store_refuses_oversize_and_leaves_no_file(tmp_path: Path) -> None:
    store = LocalStore(tmp_path, max_bytes=4)
    with pytest.raises(TooLarge):
        store.put(BytesIO(b"12345"))
    assert [p for p in (tmp_path / "tmp").iterdir()] == []
    assert not any(p.is_file() for p in tmp_path.rglob("*") if "tmp" not in p.parts)


def test_store_detects_tampering_on_read(tmp_path: Path) -> None:
    store = LocalStore(tmp_path, max_bytes=100)
    stored = store.put(BytesIO(b"original"))
    (tmp_path / stored.digest[:2] / stored.digest).write_bytes(b"changed!")
    with pytest.raises(IntegrityError):
        b"".join(store.read(stored.digest))


def test_store_delete_is_idempotent(tmp_path: Path) -> None:
    store = LocalStore(tmp_path, max_bytes=100)
    stored = store.put(BytesIO(b"gone"))
    store.delete(stored.digest)
    store.delete(stored.digest)
    assert not (tmp_path / stored.digest[:2] / stored.digest).exists()


def test_scan_reports_clean_content(clamd_tcp: str) -> None:
    assert scan(clamd_tcp, BytesIO(b"plain text"), timeout=5) is None


def test_scan_reports_the_signature_found(clamd_tcp: str) -> None:
    assert scan(clamd_tcp, BytesIO(EICAR), timeout=5) == "Eicar-Test-Signature"


def test_scan_over_a_unix_socket(clamd_socket: str) -> None:
    assert scan(clamd_socket, BytesIO(EICAR), timeout=5) == "Eicar-Test-Signature"


def test_scan_handles_empty_input(clamd_tcp: str) -> None:
    assert scan(clamd_tcp, BytesIO(b""), timeout=5) is None


def test_scan_fails_closed_when_nothing_listens(tmp_path: Path) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with pytest.raises(ScannerUnavailable):
        scan(f"127.0.0.1:{port}", BytesIO(b"x"), timeout=1)


def test_scan_fails_closed_when_clamd_hangs_up() -> None:
    class HangUpClamd(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            self.rfile.read(len(b"zINSTREAM\0") + 4)

    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), HangUpClamd)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(ScannerUnavailable):
            scan(f"127.0.0.1:{server.server_address[1]}", BytesIO(b""), timeout=5)
    finally:
        server.shutdown()
        server.server_close()


def test_scan_fails_closed_on_timeout() -> None:
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), SilentClamd)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(ScannerUnavailable):
            scan(f"127.0.0.1:{server.server_address[1]}", BytesIO(b"x"), timeout=0.2)
    finally:
        server.shutdown()
        server.server_close()


def test_scan_fails_closed_on_an_error_reply(tmp_path: Path) -> None:
    class ErrorClamd(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            self.wfile.write(b"stream: Can't allocate memory ERROR\0")

    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), ErrorClamd)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(ScannerUnavailable):
            scan(f"127.0.0.1:{server.server_address[1]}", BytesIO(b"x"), timeout=5)
    finally:
        server.shutdown()
        server.server_close()


def test_store_read_yields_chunks_of_large_files(tmp_path: Path) -> None:
    store = LocalStore(tmp_path, max_bytes=10 * 1024 * 1024)
    payload = b"a" * (200 * 1024)
    stored = store.put(BytesIO(payload))
    chunks: list[bytes] = list(store.read(stored.digest))
    assert len(chunks) > 1
    assert b"".join(chunks) == payload
