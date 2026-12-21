"""Append webhook deliveries to a JSON Lines file. An example, not production code.

The receiver listens on 127.0.0.1 and accepts POST requests. For each request
with a JSON body, it appends one line to the output file. The line holds the
time received (UTC, from this machine's clock), the Standard Webhooks headers
and the parsed body. It replies 204, or 400 when the body is not JSON.

Limits:

- It does not verify `webhook-signature`. Any local program can post data, so
  the file can hold forged payloads. Do not use this pattern on a network.
- It reads the whole body with no size limit, and handles one request at a time.

Run it with `python3 webhook_receiver.py`, or pass `--port` and `--output`.
"""

import argparse
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

DEFAULT_PORT = 8765
DEFAULT_OUTPUT = Path("/tmp/prozesswerk-webhooks.jsonl")
HEADERS = ("webhook-id", "webhook-timestamp", "webhook-signature")


def make_server(port: int, output: Path) -> HTTPServer:
    """Return a server on 127.0.0.1 that appends each valid payload to `output`.

    Args:
        port: The TCP port to bind. Zero picks a free port.
        output: The JSON Lines file to append to. It is created on first use.

    Returns:
        A server that the caller starts with `serve_forever`.
    """

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            """Record a JSON body, or refuse it with 400."""
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            try:
                payload = json.loads(body)
            except ValueError:
                self.send_error(HTTPStatus.BAD_REQUEST, "Body is not JSON")
                return
            record = {
                "received_at": datetime.now(UTC).isoformat(),
                "headers": {name: self.headers.get(name) for name in HEADERS},
                "body": payload,
            }
            with output.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record) + "\n")
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()

    return HTTPServer(("127.0.0.1", port), Handler)


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Read the port and output path, with their defaults."""
    parser = argparse.ArgumentParser(description="Record webhook deliveries.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    """Serve until interrupted."""
    args = parse_args(argv)
    with make_server(args.port, args.output) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
