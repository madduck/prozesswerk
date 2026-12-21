"""Check that the finance example's webhook receiver records valid payloads."""

import importlib.util
import json
import threading
from collections.abc import Iterator
from datetime import datetime, timedelta
from http import HTTPStatus
from http.client import HTTPConnection
from pathlib import Path

import pytest

_SCRIPT = Path("examples/finance-approval/webhook_receiver.py")
_SPEC = importlib.util.spec_from_file_location("webhook_receiver", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
receiver = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(receiver)

_HEADERS = {
    "webhook-id": "msg_1",
    "webhook-timestamp": "1767000000",
    "webhook-signature": "v1,abc",
}


@pytest.fixture
def running(tmp_path: Path) -> Iterator[tuple[int, Path]]:
    """Serve on a free port, appending to a file under `tmp_path`."""
    output = tmp_path / "webhooks.jsonl"
    server = receiver.make_server(0, output)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1], output
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def _post(port: int, body: bytes, headers: dict[str, str] | None = None) -> int:
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("POST", "/", body=body, headers=headers or {})
        return connection.getresponse().status
    finally:
        connection.close()


def test_valid_payload_is_appended_with_its_headers(running: tuple[int, Path]) -> None:
    """A JSON body gets 204 and one line with the headers and the body."""
    port, output = running
    payload = {"type": "prozesswerk.TaskCreated", "subject": "run-1", "id": "run-1:4"}
    status = _post(port, json.dumps(payload).encode(), _HEADERS)
    assert status == HTTPStatus.NO_CONTENT
    (line,) = output.read_text(encoding="utf-8").splitlines()
    record = json.loads(line)
    assert record["headers"] == _HEADERS
    assert record["body"] == payload
    received = datetime.fromisoformat(record["received_at"])
    assert received.utcoffset() == timedelta(0)


def test_each_payload_gets_its_own_line(running: tuple[int, Path]) -> None:
    """Payloads are appended in the order they arrive."""
    port, output = running
    for number in (1, 2):
        assert _post(port, json.dumps({"n": number}).encode()) == 204
    bodies = [json.loads(line)["body"] for line in output.read_text().splitlines()]
    assert bodies == [{"n": 1}, {"n": 2}]


def test_missing_headers_are_recorded_as_null(running: tuple[int, Path]) -> None:
    """A delivery without Standard Webhooks headers is still recorded."""
    port, output = running
    assert _post(port, b"{}") == 204
    record = json.loads(output.read_text())
    assert record["headers"] == {
        "webhook-id": None,
        "webhook-timestamp": None,
        "webhook-signature": None,
    }


@pytest.mark.parametrize("body", [b"not json", b"\xff"])
def test_non_json_body_is_refused_and_not_written(
    running: tuple[int, Path], body: bytes
) -> None:
    """A body that is not UTF-8 JSON gets 400 and writes nothing."""
    port, output = running
    assert _post(port, body) == HTTPStatus.BAD_REQUEST
    assert not output.exists()


def test_flags_default_to_port_8765_and_the_tmp_file() -> None:
    """Without flags the receiver uses the documented port and output path."""
    args = receiver.parse_args([])
    assert args.port == 8765
    assert args.output == Path("/tmp/prozesswerk-webhooks.jsonl")
    args = receiver.parse_args(["--port", "9000", "--output", "out.jsonl"])
    assert (args.port, args.output) == (9000, Path("out.jsonl"))
